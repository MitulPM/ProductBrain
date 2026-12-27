"""Bounded notifications and reconciliation over already accepted local files.

No OS listener, scheduled job, enumeration, path discovery or policy update.
The private owner service supplies the original selection, current grant
resolver, and atomic/idempotent evidence staging callback.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil, isfinite
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import stat
from threading import Event, RLock, Timer, current_thread
from time import monotonic
from weakref import finalize

if __package__:
    from .local_file_notifications import LeafNotifications
    from .selected_files import Entry, MAX_ENTRIES, MAX_FILE, MAX_TOTAL, _DIR, _open_at, _parts, _stamp, owner_selected, read_approved
else:
    from local_file_notifications import LeafNotifications
    from selected_files import Entry, MAX_ENTRIES, MAX_FILE, MAX_TOTAL, _DIR, _open_at, _parts, _stamp, owner_selected, read_approved

WINDOW_MAX = 4
METADATA_RECONCILE_SECONDS = 2.0
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
OPAQUE = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
EVIDENCE_REF = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
SUFFIXES = {".txt", ".md", ".markdown"}


class WatchUnavailable(ValueError):
    pass


class RootWithdrawn(WatchUnavailable):
    pass


@dataclass(frozen=True)
class WatchTarget:
    source_id: str
    selected: Entry
    original_ref: str
    original_digest: str
    cases: tuple[str, ...]


@dataclass(frozen=True)
class WatchGrant:
    workspace: str
    product: str
    authority: str
    generation: int
    selection_digest: str
    root_fingerprint: str
    expires_at: float


@dataclass(frozen=True)
class Observation:
    scope: WatchGrant
    source_id: str
    previous_ref: str
    previous_digest: str
    digest: str
    cases: tuple[str, ...]
    receipt: str


@dataclass(frozen=True)
class Change:
    observation: Observation
    evidence_ref: str


@dataclass(frozen=True)
class WatchResult:
    state: str
    checked: int = 0
    changes: tuple[Change, ...] = ()
    unavailable: int = 0


def _digest(value):
    return sha256(value).hexdigest()


def _stamp_is_file(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 <= info.st_size <= MAX_FILE


def _fingerprint_parent(info):
    return (info.st_dev, info.st_ino)


def _release_pins(pins):
    for fd in pins.values():
        try:
            os.close(fd)
        except OSError:
            pass
    pins.clear()


def _manifest(targets):
    return [[t.source_id, t.selected.path, list(t.selected.stamp), t.original_ref, t.original_digest, list(t.cases)]
            for t in targets]


def selection_digest(targets):
    """Bind the immutable selection, baseline and exact affected-case mapping."""
    return _digest(json.dumps(_manifest(targets),ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8"))


def _opaque(value):
    return isinstance(value, str) and OPAQUE.fullmatch(value) is not None


def _validate_target(target):
    if (not isinstance(target, WatchTarget) or not _opaque(target.source_id)
            or not isinstance(target.selected,Entry) or target.selected.state!="selected"
            or type(target.selected.size) is not int or not 0 <= target.selected.size <= MAX_FILE
            or not isinstance(target.selected.path,str) or len(target.selected.path)>512
            or Path(target.selected.path).suffix.lower() not in SUFFIXES
            or not isinstance(target.selected.stamp,tuple) or len(target.selected.stamp)!=5
            or any(type(part) is not int for part in target.selected.stamp)
            or target.selected.size!=target.selected.stamp[2]
            or not isinstance(target.original_ref,str) or not EVIDENCE_REF.fullmatch(target.original_ref)
            or not isinstance(target.original_digest,str) or not DIGEST.fullmatch(target.original_digest)
            or not isinstance(target.cases,tuple) or len(target.cases)>64
            or not all(_opaque(case) for case in target.cases) or len(set(target.cases))!=len(target.cases)):
        raise WatchUnavailable("The watch selection is unavailable.")
    try:
        _parts(target.selected.path)
        target.selected.path.encode("utf-8")
    except (UnicodeError,ValueError):
        raise WatchUnavailable("The watch selection is unavailable.") from None


class _BorrowedMetadataScope:
    """Worker-facing immutable grant projection with owner-controlled fence.

    The retained root never calls the underlying owner/SQLite resolver from
    a worker thread. The owner validates actual authority before admission,
    before dispatch and after terminal work; all owner revocation paths
    synchronously fence this projection before mutating the authority.
    """
    def __init__(self, root, fenced):
        self._root=root
        self._fenced=fenced

    def metadata(self):
        return self._root.metadata()

    def invalidate(self):
        self._fenced.set()
        self._root.invalidate()

    def close(self):
        self.invalidate()
        self._root.close()


class SelectedFileWatch:
    def __init__(self, root, targets, grant, resolve_grant, stage, *, clock=monotonic, coalesce=0.25, notifications=False, authority_clock=None):
        if (not isinstance(targets,tuple) or not 1<=len(targets)<=MAX_ENTRIES or not isinstance(grant,WatchGrant)
                or not callable(resolve_grant) or not callable(stage) or not callable(clock)
                or (authority_clock is not None and not callable(authority_clock))
                or type(notifications) is not bool or (notifications and len(targets)!=1)
                or type(coalesce) not in {int,float} or not isfinite(coalesce) or not 0<=coalesce<=5
                or type(grant.expires_at) not in {int,float} or not isfinite(grant.expires_at)):
            raise WatchUnavailable("The watch selection is unavailable.")
        for target in targets:
            _validate_target(target)
        if (len({t.source_id for t in targets})!=len(targets) or len({t.selected.path for t in targets})!=len(targets)
                or sum(t.selected.size for t in targets)>MAX_TOTAL or not all(_opaque(v) for v in (grant.product,grant.workspace,grant.authority))
                or type(grant.generation) is not int or grant.generation<1 or grant.selection_digest!=selection_digest(targets)
                or not isinstance(grant.root_fingerprint,str) or not DIGEST.fullmatch(grant.root_fingerprint)):
            raise WatchUnavailable("The watch selection is unavailable.")
        self._root = Path(root)
        self._grant = grant
        self._resolve = resolve_grant
        self._stage = stage
        self._coalesce = coalesce
        self._clock = clock
        # Keep debounce in its original clock domain; grants may use a
        # separately supplied suspend-inclusive deadline clock.
        self._authority_clock = clock if authority_clock is None else authority_clock
        self._targets = {target.source_id:target for target in targets}
        self._known = {target.source_id:(target.original_digest,target.original_ref) for target in targets}
        self._parents = {}
        self._root_identity = None
        self._metadata_borrow_fence = None
        # Holding only unique accepted directory descriptors prevents inode
        # identity reuse on delete/recreate. They are never used to skip
        # resolving the actual selected pathname on a future read.
        self._pinned_descriptors = {}
        self._release = finalize(self,_release_pins,self._pinned_descriptors)
        self._sequence = {}
        self._queue = {}
        self._cursor = 0
        self._notifications = notifications
        self._notice = None
        self._expiry_timer = None
        self._expiry_thread = None
        self._needs_rearm = False
        self._last_read_stamp = {}
        self._observed_stamp = {target.source_id:target.selected.stamp for target in targets}
        self._next_metadata = self._clock() + METADATA_RECONCILE_SECONDS
        self._last_metadata_utc = None
        self.fetch_attempts = 0 # Actual post-authorize file-read attempts, not queued hints.
        self._stopped = False
        self._lock = RLock()
        if not self._allowed():
            raise WatchUnavailable("The watch is not authorized.")
        try:
            with owner_selected(self._root) as (fd,fingerprint):
                if fingerprint!=grant.root_fingerprint:
                    raise WatchUnavailable("The selected folder is unavailable.")
                self._root_identity=self._pin(fd)
                for target in targets:
                    if not self._allowed():
                        raise WatchUnavailable("The watch is not authorized.")
                    parts = _parts(target.selected.path)
                    with _open_at(fd,parts[:-1],_DIR) as parent:
                        self._parents[target.source_id] = self._pin(parent)
                        entry = Entry(parts[-1],target.selected.size,target.selected.stamp,"selected")
                        raw,_,_ = read_approved(parent,entry)
                        if _digest(raw)!=target.original_digest:
                            raise WatchUnavailable("Select and review the baseline again.")
                        if notifications:
                            self._arm_notice(parent,parts[-1],entry.stamp)
        except (OSError,ValueError,TypeError):
            self.disable()
            raise WatchUnavailable("The selected baseline is unavailable.") from None
        if notifications:
            # The Settings pane may close while the owner is still running.
            # This timer only releases metadata descriptors/queued hints at
            # the known grant deadline; it never reads a file or stages data.
            try:
                self._expiry_timer=Timer(max(0,self._grant.expires_at-self._authority_clock()),self.disable)
                self._expiry_timer.daemon=True
                self._expiry_thread=self._expiry_timer
                self._expiry_timer.start()
            except (OSError,ValueError):
                self.disable()
                raise WatchUnavailable("Local file notification expiry is unavailable.") from None

    def _arm_notice(self, parent, leaf, expected_stamp):
        if not self._allowed():
            raise WatchUnavailable("The watch is not authorized.")
        if not hasattr(os,"O_PATH"):
            raise WatchUnavailable("Local file notifications are unavailable.")
        with _open_at(parent,[leaf],os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC) as fd:
            info=os.fstat(fd)
            if not _stamp_is_file(info) or _stamp(info)!=expected_stamp:
                raise WatchUnavailable("The selected file changed before notification binding.")
            notice=LeafNotifications(fd)
        if self._notice is not None:self._notice.close()
        self._notice=notice
        self._needs_rearm=False

    def _rearm_after_read(self, root, target):
        if not self._notifications or not self._needs_rearm:return
        try:
            parts=_parts(target.selected.path)
            with _open_at(root,parts[:-1],_DIR) as parent:
                if _fingerprint_parent(os.fstat(parent))!=self._parents[target.source_id]:
                    raise WatchUnavailable("The selected parent is unavailable.")
                self._arm_notice(parent,parts[-1],self._last_read_stamp[target.source_id])
        except (OSError,ValueError,KeyError):
            # Another edit raced the rebind. Queue a later explicit stable
            # read rather than silently missing it or reading in background.
            self.notify(target.source_id)

    def _metadata_stamp(self, target):
        """Re-resolve exactly one already selected leaf; never open its content."""
        with owner_selected(self._root) as (fd,fingerprint):
            if fingerprint!=self._grant.root_fingerprint:
                raise RootWithdrawn("The selected folder is unavailable.")
            parts=_parts(target.selected.path)
            with _open_at(fd,parts[:-1],_DIR) as parent:
                if _fingerprint_parent(os.fstat(parent))!=self._parents[target.source_id]:
                    raise WatchUnavailable("The selected parent is unavailable.")
                info=os.stat(parts[-1],dir_fd=parent,follow_symlinks=False)
                if not _stamp_is_file(info):
                    raise WatchUnavailable("The selected file is unavailable.")
                return _stamp(info)

    def poll_notifications(self):
        """Drain hints and periodically check only the selected leaf metadata.

        The existing ordinary visible Settings poll/resume drives this check.
        It never reads file contents, enumerates a directory or stages data.
        """
        with self._lock:
            if not self._allowed():
                self.disable()
                return False
            if not self._notifications:return bool(self._queue)
            target=next(iter(self._targets.values()))
            hint=rearm=False
            if self._notice is not None:
                hint,rearm=self._notice.drain()
                if rearm:
                    self._notice.close()
                    self._notice=None
                    self._needs_rearm=True
            now=self._clock()
            if hint or now>=self._next_metadata:
                try:
                    stamp=self._metadata_stamp(target)
                except (OSError,ValueError):
                    self.disable()
                    return False
                if not self._allowed():
                    self.disable()
                    return False
                # Explain only a successful authorized metadata observation,
                # never the initial content verification or a queued hint.
                self._last_metadata_utc=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
                self._next_metadata=now+METADATA_RECONCILE_SECONDS
                if stamp!=self._observed_stamp[target.source_id]:
                    self._observed_stamp[target.source_id]=stamp
                    # A new stamp restarts debounce; repeated polls or duplicate
                    # hints for the same stamp never postpone an existing read.
                    self.notify(target.source_id)
                elif (hint or rearm) and target.source_id not in self._queue:
                    # A genuine hint without a new stamp remains an
                    # explicit read suggestion, not proof of changed bytes.
                    self.notify(target.source_id)
            return bool(self._queue)

    def metadata_status(self):
        """Read-only current-grant status; never schedules or performs a check.

        Next eligibility is relative to the existing visible-owner poll, not
        a background schedule. UTC explains the last observation only.
        """
        with self._lock:
            if not self._notifications or not self._allowed():return None
            try:
                now=self._clock()
                remaining=self._grant.expires_at-self._authority_clock()
                if not isfinite(now) or not isfinite(remaining) or remaining<=0 or not self._allowed():return None
                delay=max(0,self._next_metadata-now)
                if delay>METADATA_RECONCILE_SECONDS+1e-6:return None
                return {"last_checked_utc":self._last_metadata_utc,
                        "next_eligible_ms":min(ceil(METADATA_RECONCILE_SECONDS*1000),ceil(delay*1000)) if delay<remaining else None}
            except (TypeError,ValueError,OSError):return None

    def active(self):
        with self._lock:
            return self._allowed()

    def borrow_metadata_root(self):
        """Internal explicit-foreground capture for future qualified monitoring.

        No IPC operation calls this. The native owner must independently prove
        the trusted lifecycle/inhibitor before enabling any polling. Borrow
        only the already approved exact one-source watch; do not issue or
        extend a grant, enumerate paths, read content, or schedule work.
        """
        if __package__:
            from .local_metadata_boundary import RetainedLocalMetadataRoot
        else:
            from local_metadata_boundary import RetainedLocalMetadataRoot
        with self._lock:
            if (not self._allowed() or not self._notifications or len(self._targets)!=1
                    or self._root_identity not in self._pinned_descriptors or self._queue
                    or (self._metadata_borrow_fence is not None and not self._metadata_borrow_fence.is_set())):
                raise WatchUnavailable("The selected metadata scope is unavailable.")
            target=next(iter(self._targets.values()))
            if self._known[target.source_id]!=(target.original_digest,target.original_ref):
                raise WatchUnavailable("Select and review the baseline again.")
            # Existing foreground selection is resolved once here, then only
            # the retained O_PATH descriptor may be used by the metadata worker.
            # Freeze only the exact immutable grant, never the owner
            # resolver. Its owner-controlled Event fences any worker before
            # the authority is withdrawn or foreground content is reviewed.
            grant=self._grant
            fenced=Event()
            self._metadata_borrow_fence=fenced
            def resolve():
                return None if fenced.is_set() else grant
            try:
                with owner_selected(self._root) as (fd,fingerprint):
                    if (fingerprint!=grant.root_fingerprint
                            or _fingerprint_parent(os.fstat(fd))!=self._root_identity
                            or not self._allowed()):
                        raise WatchUnavailable("The selected metadata scope is unavailable.")
                    root=RetainedLocalMetadataRoot(fd,str(self._root),self._parents[target.source_id],
                        target,grant,resolve,self._authority_clock)
                if not self._allowed():
                    fenced.set();root.close()
                    raise WatchUnavailable("The selected metadata scope is unavailable.")
                return _BorrowedMetadataScope(root,fenced)
            except (OSError,ValueError,TypeError,KeyError):
                fenced.set()
                raise WatchUnavailable("The selected metadata scope is unavailable.") from None

    def metadata_borrow_current(self):
        # Owner-loop scope query only; no filesystem operations or callback.
        fence=self._metadata_borrow_fence
        return fence is not None and not fence.is_set()

    def invalidate_metadata_borrow(self):
        # No lock acquisition, callback, worker join or descriptor close.
        # Event.set is the immediate loss fence; the owner runtime owns the
        # terminal worker acknowledgement and eventual retained-root close.
        fence=self._metadata_borrow_fence
        if fence is not None:fence.set()

    def pending_delay(self):
        with self._lock:
            if not self._allowed() or not self._queue:return 0
            return max(0,min(self._queue.values())-self._clock())

    def _pin(self, fd):
        identity = _fingerprint_parent(os.fstat(fd))
        if identity not in self._pinned_descriptors:
            self._pinned_descriptors[identity] = os.dup(fd)
        return identity

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.disable()

    def _allowed(self):
        if self._stopped:
            return False
        try:
            now = self._authority_clock()
            return bool(type(now) in {int,float} and isfinite(now) and now < self._grant.expires_at and self._resolve() == self._grant)
        except Exception:
            return False

    def disable(self):
        with self._lock:
            self.invalidate_metadata_borrow()
            self._stopped = True
            self._queue.clear()
            if self._expiry_timer is not None:
                self._expiry_timer.cancel()
                self._expiry_timer=None
            if self._notice is not None:
                self._notice.close()
                self._notice=None
            self._release()

    def shutdown(self, timeout=1.0):
        """Owner-loop terminal cleanup; never invoked from the timer itself.

        Retain the original expiry thread handle even if disable already
        cleared its scheduling slot. Join outside the watch lock, because
        the expiry callback may be finishing its same descriptor cleanup.
        """
        self.disable()
        thread=self._expiry_thread
        if thread is not None:
            if thread is current_thread():return False
            if thread.ident is not None:thread.join(timeout)
            if thread.is_alive():return False
            self._expiry_thread=None
        with self._lock:
            return self._stopped and not self._queue and self._expiry_timer is None and self._notice is None and not self._pinned_descriptors

    def notify(self, source_id):
        """Hint for a known opaque selection only; input never becomes a path."""
        with self._lock:
            if not self._allowed():
                self.disable()
                return False
            if not isinstance(source_id,str) or source_id not in self._targets:
                return False
            self._queue[source_id] = self._clock() + self._coalesce
            return True

    def _read(self, fd, target):
        parts = _parts(target.selected.path)
        with _open_at(fd,parts[:-1],_DIR) as parent:
            if _fingerprint_parent(os.fstat(parent)) != self._parents[target.source_id]:
                raise WatchUnavailable("The selected file is unavailable.")
            info = os.stat(parts[-1],dir_fd=parent,follow_symlinks=False)
            if not _stamp_is_file(info):
                raise WatchUnavailable("The selected file is unavailable.")
            entry = Entry(parts[-1],info.st_size,_stamp(info),"selected")
            raw,_,_ = read_approved(parent,entry)
        # Re-open through the actual chosen pathname, never through a renamed
        # root's retained file descriptor. A stable editor atomic save at the
        # explicitly selected leaf is accepted; substituted parents are not.
        with owner_selected(self._root) as (verify_root,fingerprint):
            if fingerprint!=self._grant.root_fingerprint:
                raise RootWithdrawn("The selected folder is unavailable.")
            with _open_at(verify_root,parts[:-1],_DIR) as parent:
                if (_fingerprint_parent(os.fstat(parent)) != self._parents[target.source_id]
                        or _stamp(os.stat(parts[-1],dir_fd=parent,follow_symlinks=False))!=entry.stamp):
                    raise WatchUnavailable("The selected file changed while reading.")
        self._last_read_stamp[target.source_id]=entry.stamp
        self._observed_stamp[target.source_id]=entry.stamp
        return raw

    def tick(self, *, reconcile=False, limit=WINDOW_MAX):
        """Run bounded owner-triggered work. Wake/sleep reconciliation is opt-in."""
        if type(limit) is not int or not 1<=limit<=WINDOW_MAX:
            raise WatchUnavailable("The watch request is outside its bounded window.")
        with self._lock:
            if not self._allowed():
                self.disable()
                return WatchResult("disabled")
            now = self._clock()
            hints = [source for source,deadline in self._queue.items() if now>=deadline][:limit]
            # Reserve a slot for periodic catch-up so a constantly signaled
            # source cannot starve a silently changed file.
            ready = hints[:limit-1] if reconcile else hints
            if reconcile and len(ready)<limit:
                ordered = tuple(self._targets)
                for _ in ordered:
                    if len(ready)>=limit:
                        break
                    source = ordered[self._cursor]
                    self._cursor = (self._cursor+1)%len(ordered)
                    if source not in ready and (source not in self._queue or now>=self._queue[source]):
                        ready.append(source)
                for source in hints:
                    if len(ready)>=limit:
                        break
                    if source not in ready:
                        ready.append(source)
            if not ready:
                return WatchResult("waiting")
            # Explicit foreground content review supersedes the old borrowed
            # baseline. Fence it before any new selected-source read.
            self.invalidate_metadata_borrow()
            changes=[]
            checked=0
            unavailable=0
            try:
                with owner_selected(self._root) as (fd,fingerprint):
                    if fingerprint!=self._grant.root_fingerprint:
                        self.disable()
                        return WatchResult("unavailable")
                    for source in ready:
                        if not self._allowed():
                            self.disable()
                            return WatchResult("disabled")
                        target = self._targets[source]
                        self._queue.pop(source,None)
                        checked += 1
                        self.fetch_attempts += 1
                        try:
                            raw = self._read(fd,target)
                        except RootWithdrawn:
                            self.disable()
                            return WatchResult("unavailable")
                        except (OSError,ValueError):
                            unavailable += 1
                            continue
                        if not self._allowed():
                            self.disable()
                            return WatchResult("disabled")
                        digest = _digest(raw)
                        previous,reference = self._known[source]
                        if digest==previous:
                            self._rearm_after_read(fd,target)
                            continue
                        # The owner recorder fences its transaction with the
                        # supplied current-grant check and dedupes this receipt.
                        material = [self._grant.workspace,self._grant.product,self._grant.generation,
                                    self._grant.selection_digest,source,reference,previous,digest,self._sequence.get(source,0)]
                        receipt = _digest(json.dumps(material,separators=(",",":")).encode())
                        observation = Observation(self._grant,source,reference,previous,digest,target.cases,receipt)
                        try:
                            next_ref = self._stage(observation,raw,self._allowed)
                        except Exception:
                            next_ref = None
                        if not self._allowed():
                            self.disable()
                            return WatchResult("disabled")
                        if not isinstance(next_ref,str) or not EVIDENCE_REF.fullmatch(next_ref):
                            unavailable += 1
                            continue
                        self._known[source]=(digest,next_ref)
                        self._sequence[source]=self._sequence.get(source,0)+1
                        changes.append(Change(observation,next_ref))
                        self._rearm_after_read(fd,target)
            except (OSError,ValueError):
                self.disable()
                return WatchResult("unavailable")
            return WatchResult("checked" if not unavailable else "partial",checked,tuple(changes),unavailable)


def stage_local_evidence(store, observation, raw, current_grant):
    """Local EvidenceStore handoff for an authorized serialized owner operation.

    The service serializes this callback with grant changes. Exact source
    and product proof are rechecked; no product policy or case is edited.
    """
    if not current_grant() or _digest(raw)!=observation.digest:
        return None
    prior = store.passage(observation.scope.product,observation.previous_ref,None,None)
    if prior["reference"]!=observation.previous_ref or _digest(prior["raw"])!=observation.previous_digest:
        return None
    if not current_grant():
        return None
    return store.ingest(observation.scope.product,prior["caption"],raw,observation.previous_ref)
