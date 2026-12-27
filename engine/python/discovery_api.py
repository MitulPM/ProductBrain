"""Approved Linux folder staging. The path is supplied only by the native picker."""
import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from uuid import uuid4
import time
from datetime import datetime, timezone, timedelta
from dataclasses import replace
from math import ceil, isfinite

if __package__:
    from .owner_metadata_lifecycle import OwnerMetadataLifecycle
    from .owner_metadata_runtime import OwnerMetadataRuntime
    from .draft_store import DraftStore, _readonly
    from .draft_api import action as draft_action
    from .evidence_api import _existing_product, _private_file, ingestion_policy, action as evidence_action
    from .evidence_store import DamagedRevision, EvidenceStore, MAX_LINES, MissingRevision, _validate
    from .selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
    from .selected_file_watch import SelectedFileWatch, WatchGrant, WatchTarget, selection_digest, stage_local_evidence
else:
    from owner_metadata_lifecycle import OwnerMetadataLifecycle
    from owner_metadata_runtime import OwnerMetadataRuntime
    from draft_store import DraftStore, _readonly
    from draft_api import action as draft_action
    from evidence_api import _existing_product, _private_file, ingestion_policy, action as evidence_action
    from evidence_store import DamagedRevision, EvidenceStore, MAX_LINES, MissingRevision, _validate
    from selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
    from selected_file_watch import SelectedFileWatch, WatchGrant, WatchTarget, selection_digest, stage_local_evidence


# Give selected-file bursts a perceptible settling state in the visible
# 500ms status poll. Manual one-shot refresh is unchanged; metadata still
# cannot read source bytes or stage evidence without the owner's Run.
LOCAL_NOTIFICATION_SETTLE_SECONDS = 1.25


class GrantClockUnavailable(ValueError):
    """No suspend-inclusive deadline can be established on this host."""


def grant_clock():
    # CLOCK_MONOTONIC on Linux excludes host suspend. Owner duration must
    # not be extended by sleep, nor by wall-clock corrections.
    try:
        now=time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError,OSError,ValueError) as exc:
        raise GrantClockUnavailable("Local source permission clock is unavailable.") from exc
    if not isfinite(now) or now<0:
        raise GrantClockUnavailable("Local source permission clock is unavailable.")
    return now


# Ordinary foreground fallback only: a paired suspend-inclusive clock gap
# can invalidate prior authority after observed resume. It is NOT a trusted
# pre-sleep notification, delay inhibitor, or background activation.
RESUME_GAP_SECONDS=0.25

def suspend_gap():
    try:
        before=time.clock_gettime(time.CLOCK_MONOTONIC)
        boot=time.clock_gettime(time.CLOCK_BOOTTIME)
        after=time.clock_gettime(time.CLOCK_MONOTONIC)
    except (AttributeError,OSError,ValueError):return None
    if not all(isfinite(n) and n>=0 for n in (before,boot,after)) or after<before or after-before>0.1:return None
    gap=boot-(before+after)/2
    return max(0,gap) if gap>=-0.1 else None


class Discovery:
    def __init__(self, workspace, *, approval_owner=None, owner_binding=None):
        self.workspace = Path(workspace)
        self._approvals = approval_owner
        self._choice = None
        self._eligible = None
        self._grant = None
        self._grant_gap = None
        self._watch = None
        self._connector_state = "unselected"
        self._revoked_selection = None
        self._session = uuid4().hex
        self._fetch_attempts = 0
        self._expires_utc = None
        self._last_success_utc = None
        self._last_change = None
        self._notification_mode=False
        self._closed=False
        self._retired_watch=None
        self._metadata_lifecycle=OwnerMetadataLifecycle()
        # No scheduler or IPC enables this runtime. The existing ordinary
        # owner remains default-off until exact native admission is qualified.
        self._metadata_runtime=OwnerMetadataRuntime(self._metadata_lifecycle,grant_clock,
            lambda:self._grant if self._resume_current() else None,self._metadata_scope_current,owner_binding=owner_binding)

    def _resume_status(self):
        baseline=self._grant_gap;gap=suspend_gap()
        if baseline is None or gap is None or gap<baseline-0.1:return 'unavailable'
        return 'resume_review_required' if gap-baseline>=RESUME_GAP_SECONDS else 'current'

    def _resume_current(self):
        return self._grant is not None and self._resume_status()=='current'

    def _metadata_scope_current(self,grant):
        # Only the serialized owner loop calls this: never the filesystem
        # worker. Revalidate mutable owner authority, ingestion policy and
        # active product before dispatch and after actual worker termination.
        try:
            return (self._grant==grant and self._resume_current() and self._eligible is not None
                    and self._notification_mode and self._watch is not None
                    and self._watch.active() and self._watch.metadata_borrow_current()
                    and not ingestion_policy(self.workspace)["paused"]
                    and _existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))==grant.product
                    and self._eligible["product"]==grant.product)
        except (OSError,ValueError,KeyError,sqlite3.Error):
            return False

    @staticmethod
    def _utc(value):
        return value.isoformat(timespec="seconds").replace("+00:00","Z")

    def _saved_scope(self, product):
        # Only the current saved local draft, never an inferred source/case
        # link, renderer-supplied case identity, or other product inventory.
        result=draft_action(self.workspace,"read_draft",None)
        if result.get("state")!="draft":return None
        saved=result.get("record",{})
        return saved if saved.get("product")==product and saved.get("revision",0)>0 else None

    def _approval_utc(self):
        now=self._approvals.clock() if self._approvals and self._approvals.clock else datetime.now(timezone.utc)
        return now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")

    def _linked_case_scope(self, product, target):
        if self._approvals is None:return ()
        saved=self._saved_scope(product)
        if saved is None:return ()
        utc=self._approval_utc()
        links=[]
        # Draft schema independently bounds this to at most fifty cases.
        for case in saved["body"]["cases"]:
            accepted=self._approvals("read_baseline",{"product":product,"case_id":case["id"],
                                                       "recorded_at":utc,"effective_at":utc})
            if accepted.get("state")!="accepted":continue
            basis=accepted["selection"]["basis"]
            if (basis["product"],basis["case_id"],basis["draft"])!=(product,case["id"],saved["draft"]):continue
            if any(pin["source_id"]==target.source_id and pin["reference"]==target.original_ref for pin in basis["pins"]):
                links.append((case["id"],accepted["receipt"]))
        if self._saved_scope(product)!=saved:return ()
        return tuple(links)

    def _change_review(self):
        change=self._last_change
        if change is None:return None
        try:
            if _existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))!=change["product"]:
                return None
            saved=self._saved_scope(change["product"])
            cases=[]
            if saved is not None and self._approvals is not None:
                utc=self._approval_utc()
                for case_id,receipt in change["links"]:
                    row=next((case for case in saved["body"]["cases"] if case["id"]==case_id),None)
                    if row is None:continue
                    correction=self._approvals.correction_context(change["product"],case_id,saved["draft"],utc)
                    if (correction is not None and correction["previous_receipt"]==receipt
                        and correction["original"]["reference"]==change["original"]
                        and correction["replacement"]["reference"]==change["reference"]):
                        cases.append({"name":row["name"],"condition":row["condition"],"active":case_id==saved["body"]["active_case"]})
                if self._saved_scope(change["product"])!=saved:cases=[]
            return {"reference":change["reference"],"cases":cases}
        except (DamagedRevision,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
            return None

    def _connector_status(self):
        state=self._connector_state
        result={"state":state,"fetch_attempts":self._fetch_attempts,
                "health":"checked_local" if state in {"active","queued"} and self._last_success_utc else "not_current",
                "expires_at_utc":self._expires_utc,"last_success_utc":self._last_success_utc}
        if self._eligible and state in {"eligible","active","queued"}:
            result["source"]=self._eligible["target"].selected.path
            result["selection"]=self._eligible["selection"]
        review=self._change_review()
        if review is not None:result["staged_change"]=review
        if state in {"active","queued"} and self._grant:
            result["remaining_ms"]=max(0,ceil((self._grant.expires_at-grant_clock())*1000))
            if self._notification_mode:
                metadata=self._watch.metadata_status() if self._watch is not None else None
                if metadata is None:
                    self._stop_connector("expired" if grant_clock()>=self._grant.expires_at else "unavailable")
                    return self._connector_status()
                result["mode"]="notifications"
                result["metadata"]=metadata
                if state=="queued" and self._watch is not None:
                    result["pending_ms"]=max(0,ceil(self._watch.pending_delay()*1000))
        return result

    def _stop_connector(self,state="revoked"):
        # Future background mode must share this exact owner revocation edge.
        # No worker or inhibitor is activated by the current ordinary path.
        self._metadata_runtime.stop(state)
        if self._watch is not None:
            self._watch.invalidate_metadata_borrow()
        self._grant=None
        self._grant_gap=None
        if self._watch is not None:
            self._fetch_attempts=self._watch.fetch_attempts
            # Retain any not-yet-terminal expiry worker rather than lose the
            # only cleanup identity. No grant remains active during cleanup.
            if not self._watch.shutdown():self._retired_watch=self._watch
            self._watch=None
        self._revoked_selection=self._eligible["selection"] if self._eligible else None
        self._eligible=None
        self._connector_state=state
        self._notification_mode=False
        if state=="unselected":
            self._expires_utc=None
            self._last_success_utc=None
            self._last_change=None

    def close_session(self):
        """Exact parent lease ended. Fence queued/metadata work before exit."""
        self._closed=True
        self._choice=None
        self._stop_connector('quit')
        if self._retired_watch is not None:
            if not self._retired_watch.shutdown():return False
            self._retired_watch=None
        return self._metadata_runtime.shutdown()


    def _local_connector(self,name,value):
        eligible=self._eligible
        if eligible:
            try:
                valid=_existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))==eligible["product"]
            except (MissingRevision,OSError,sqlite3.Error,ValueError):
                valid=False
            if not valid or self._grant and grant_clock()>=self._grant.expires_at:
                self._stop_connector("expired")
                eligible=None
            elif self._grant is not None:
                resume=self._resume_status()
                if resume!='current':
                    self._stop_connector(resume);eligible=None
        if name=="read_local_connector":
            if value!={}:return {"state":"unavailable"}
        elif eligible is None:
            if (name=="run_local_connector" and self._connector_state in {"revoked","expired","resume_review_required"}
                and self._revoked_selection is not None and value=={"selection":self._revoked_selection}):
                return self._connector_status()
            return {"state":"unavailable"}
        elif name=="authorize_local_connector":
            if (set(value) not in ({"selection","choice"},{"selection","choice","duration_seconds"})
                    or value.get("selection")!=eligible["selection"] or value.get("choice") not in
                    ("authorize_one_local_source","watch_one_local_source")
                    or type(value.get("duration_seconds",600)) is not int or value.get("duration_seconds",600) not in (60,600)):
                return {"state":"unavailable"}
        elif value!={"selection":eligible["selection"]}:
            return {"state":"unavailable"}
        # Status drains only metadata for an explicitly chosen notification
        # grant. Neither a hint nor a status request reads source contents.
        if (self._notification_mode and self._watch is not None
            and name in {"read_local_connector","queue_local_connector","run_local_connector"}):
            queued=self._watch.poll_notifications()
            if not self._watch.active():
                self._stop_connector("expired" if grant_clock()>=self._grant.expires_at else "unavailable")
                return self._connector_status()
            if queued:self._connector_state="queued"
        if name=="revoke_local_connector":
            self._stop_connector()
        elif name=="authorize_local_connector":
            if self._connector_state!="eligible" or eligible is None:
                return {"state":"unavailable"}
            gap=suspend_gap()
            if gap is None:
                self._stop_connector('unavailable');return {'state':'unavailable'}
            target=eligible["target"]
            links=self._linked_case_scope(eligible["product"],target)
            target=replace(target,cases=tuple(case for case,_ in links))
            eligible["links"]=links
            duration=value.get("duration_seconds",600)
            notifications=value["choice"]=="watch_one_local_source"
            grant=WatchGrant(self._session,eligible["product"],uuid4().hex,1,
                selection_digest((target,)),eligible["key"],grant_clock()+duration)
            self._expires_utc=self._utc(datetime.now(timezone.utc)+timedelta(seconds=duration))
            self._last_success_utc=None
            self._grant=grant
            self._grant_gap=gap
            def stage(observation,raw,allowed):
                if (not allowed() or self._eligible is not eligible or
                    _existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))!=eligible["product"]):
                    return None
                with closing(sqlite3.connect(_private_file(self.workspace,"evidence-v1.sqlite3"),isolation_level=None)) as db:
                    db.execute("PRAGMA trusted_schema=OFF")
                    store=EvidenceStore(db)
                    previous=store.passage(observation.scope.product,observation.previous_ref)
                    if (previous["source_id"]!=target.source_id or observation.source_id!=target.source_id
                        or sha256(previous["raw"]).hexdigest()!=observation.previous_digest):
                        return None
                    # Do not fork a correction chain or pretend an earlier
                    # identical-content revision is a new observed successor.
                    if (db.execute("SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                                   (observation.scope.product,observation.previous_ref)).fetchone()
                        or db.execute("SELECT 1 FROM evidence_revisions WHERE product=? AND source_id=? AND content_sha=? LIMIT 1",
                                      (observation.scope.product,target.source_id,observation.digest)).fetchone()):
                        return None
                    reference=stage_local_evidence(store,observation,raw,allowed)
                    if reference is None or store.prior_of(observation.scope.product,reference)!=observation.previous_ref:
                        return None
                    return reference
            try:
                self._watch=SelectedFileWatch(eligible["root"],(target,),grant,lambda:self._grant if self._resume_current() else None,stage,
                    coalesce=LOCAL_NOTIFICATION_SETTLE_SECONDS if notifications else 0,notifications=notifications,authority_clock=grant_clock)
            except (OSError,ValueError):
                self._stop_connector("expired" if grant_clock()>=grant.expires_at else "unavailable")
            else:
                self._connector_state="active"
                self._notification_mode=notifications
                self._fetch_attempts=0
                self._last_success_utc=self._utc(datetime.now(timezone.utc))
        elif name=="queue_local_connector":
            if self._notification_mode and self._connector_state=="queued":
                return self._connector_status()
            if self._connector_state!="active" or self._watch is None or eligible is None:
                return {"state":"unavailable"}
            if self._watch.notify(eligible["target"].source_id):
                self._connector_state="queued"
            else:self._stop_connector("expired" if grant_clock()>=self._grant.expires_at else "unavailable")
        elif name=="run_local_connector":
            if self._connector_state=="queued" and self._watch is not None:
                # Explicit visible owner review supersedes any retained
                # background metadata scope before content can be read.
                self._metadata_runtime.stop("foreground_review")
                result=self._watch.tick(reconcile=True,limit=1)
                self._fetch_attempts=self._watch.fetch_attempts
                if result.changes:
                    changed=result.changes[0]
                    self._last_change={"product":eligible["product"],"reference":changed.evidence_ref,
                                       "original":eligible["target"].original_ref,"links":eligible.get("links",())}
                if result.state=="checked":
                    if grant_clock()>=self._grant.expires_at:self._stop_connector("expired")
                    else:
                        queued=self._notification_mode and self._watch.poll_notifications()
                        if not self._watch.active():
                            self._stop_connector("expired" if grant_clock()>=self._grant.expires_at else "unavailable")
                        else:
                            self._connector_state="queued" if queued else "active"
                            self._last_success_utc=self._utc(datetime.now(timezone.utc))
                elif result.state=="waiting" and self._notification_mode:
                    self._connector_state="queued"
                else:self._stop_connector("expired" if grant_clock()>=self._grant.expires_at else "unavailable")
            elif self._connector_state not in {"expired","revoked"}:
                return {"state":"unavailable"}
        elif name!="read_local_connector":
            return {"state":"unavailable"}
        # A status response can arrive just as the real grant expires.
        if self._grant is not None and grant_clock()>=self._grant.expires_at:
            self._stop_connector("expired")
        return self._connector_status()

    def stop_for_ingestion_pause(self):
        # A later resume never restores a previously eligible or granted read.
        # Staged bytes stay inspectable and discardable; no source is reread.
        if self._choice is not None:
            self._choice["ingestion_fenced"] = True
        if self._eligible is not None or self._watch is not None or self._grant is not None:
            self._stop_connector("revoked")

    def __call__(self, name, value):
        try:
            if self._closed:return {"state":"unavailable"}
            if name == "change_ingestion_policy":
                result = evidence_action(self.workspace,name,value)
                if (result.get("state")=="ingestion_policy" and result.get("paused") is True
                        or result.get("state")=="unavailable" and type(value) is dict
                        and value.keys()=={"product","generation","choice"}
                        and value.get("choice")=="pause_new_ingestion"):
                    # A storage failure cannot establish a durable pause.
                    # Cancel existing in-memory read authority anyway for a
                    # well-formed pause request; the UI must report uncertainty.
                    self.stop_for_ingestion_pause()
                return result
            # Before exposing an existing grant or a source read, not merely
            # when its bytes reach SQLite. A broken policy must not present a
            # healthy last probe as active authority.
            if name == "read_local_connector" and (self._eligible is not None or self._grant is not None):
                try:
                    if ingestion_policy(self.workspace)["paused"]:
                        self.stop_for_ingestion_pause()
                except (MissingRevision, OSError, sqlite3.Error, ValueError):
                    self.stop_for_ingestion_pause()
            if name in {"discover_preview","discover_step","retain_staged_source",
                        "authorize_local_connector","queue_local_connector","run_local_connector"}:
                try:
                    paused = ingestion_policy(self.workspace)["paused"]
                except (MissingRevision, OSError, sqlite3.Error, ValueError):
                    self.stop_for_ingestion_pause()
                    return {"state":"unavailable"}
                if paused:
                    self.stop_for_ingestion_pause()
                    return {"state":"ingestion_paused"}
                if name=="discover_step" and self._choice is not None and self._choice.get("ingestion_fenced"):
                    return {"state":"unavailable"}
            return self._handle(name, value)
        except GrantClockUnavailable:
            # A failed clock cannot keep or later restore this selection's
            # authority. The user must review a fresh source selection.
            self._stop_connector("unavailable")
            return {"state":"unavailable"}
        except (DamagedRevision, MissingRevision, OSError, sqlite3.Error, ValueError):
            return {"state":"unavailable"}

    def _snapshot(self, selection, staged):
        choice = self._choice
        if (choice is None or selection != choice["selection"]
                or not isinstance(staged,str) or len(staged)!=32):
            raise MissingRevision("Select an exact staged snapshot.")
        selected = choice["staged"].get(staged)
        if selected is None:
            raise MissingRevision("The snapshot is outside the selection.")
        drafts = _private_file(self.workspace, "drafts-v1.sqlite3")
        product = _existing_product(drafts)
        if product != choice["product"]:
            raise MissingRevision("The selected product changed.")
        path, digest = selected
        # The token only addresses the immutable local staged snapshot. Never
        # follow or reread the original path and never open accepted evidence.
        dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
        if not dest.exists():
            raise MissingRevision("The snapshot is no longer staged.")
        with closing(_readonly(dest)) as db:
            row = db.execute("""SELECT CASE WHEN length(raw)<=? THEN raw ELSE NULL END, flagged
                                FROM staged_source
                                WHERE product=? AND root=? AND path=? AND digest=?""",
                             (MAX_FILE, product, choice["key"], path, digest)).fetchone()
        if row is None:
            raise MissingRevision("The exact snapshot is no longer staged.")
        raw, flagged = row
        if not isinstance(raw, bytes) or sha256(raw).hexdigest() != digest:
            raise DamagedRevision("The staged bytes changed.")
        offsets = _validate(raw)
        if _existing_product(drafts) != product or choice is not self._choice:
            raise MissingRevision("The selected product or root changed.")
        return choice, path, raw, offsets, flagged

    def _inspect_staged(self, value):
        if value.keys() != {"selection","staged","start_line","end_line"}:
            return {"state":"unavailable"}
        choice, path, raw, offsets, flagged = self._snapshot(value["selection"],value["staged"])
        a, b = value["start_line"], value["end_line"]
        if (a is not None or b is not None) and (
                type(a) is not int or type(b) is not int or not 1 <= a <= b <= MAX_LINES):
            return {"state":"invalid_locator"}
        if a is None:
            exact = raw
        elif b <= len(offsets):
            exact = raw[offsets[a - 1][0]:offsets[b - 1][1]]
        else:
            return {"state":"invalid_locator"}
        if a is None and raw and flagged==0:
            choice["reviewed"].add(value["staged"])
        return {"state":"staged_passage","can_retain":a is None and bool(raw) and flagged==0,"passage":{
            "file":path,"staged":value["staged"],"encoding":"utf-8",
            "start_line":a,"end_line":b,"lines":len(offsets),
            "bytes":base64.b64encode(exact).decode("ascii"),
        }}

    def _retain_staged(self,value):
        if (value.keys()!={"selection","staged","choice"} or value["choice"]!="keep_as_evidence"
                or not isinstance(value["staged"],str)):
            return {"state":"unavailable"}
        choice,path,raw,_,flagged=self._snapshot(value["selection"],value["staged"])
        if value["staged"] not in choice["reviewed"] or flagged!=0 or not raw:
            return {"state":"unavailable"}
        # Distinguish same-named files from different selected roots and
        # relative paths; never send the private origin to the renderer.
        origin=sha256((choice["key"]+"\0"+path).encode("utf-8")).hexdigest()
        dest=_private_file(self.workspace,"evidence-v1.sqlite3")
        with closing(sqlite3.connect(dest,isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            store=EvidenceStore(db)
            reference=store.retain_selected_snapshot(choice["product"],origin,Path(path).name,raw)
            source=store.passage(choice["product"],reference)["source_id"]
            current=not db.execute("SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                                   (choice["product"],reference)).fetchone()
        # Keeping evidence grants no future read. Expose only this exact
        # retained selection for a separate explicit session grant in Settings.
        self._stop_connector("unselected")
        matches=[row for row in choice["rows"] if row.path==path and row.state=="selected"]
        if len(matches)==1 and current and not choice.get("ingestion_fenced"):
            self._eligible={"selection":uuid4().hex,"root":choice["path"],"key":choice["key"],"product":choice["product"],
                "target":WatchTarget(source,matches[0],reference,sha256(raw).hexdigest(),())}
            self._connector_state="eligible"
        elif not current:
            # Keeping an already retained historical copy is safe, but it
            # cannot be used to authorize a new watch from a stale revision.
            self._connector_state="stale_source"
        return {"state":"retained_evidence","reference":reference}

    def _handle(self, name, value):
        if self._closed:return {"state":"unavailable"}
        if self._retired_watch is not None:
            if not self._retired_watch.shutdown():return {"state":"unavailable"}
            self._retired_watch=None
        if not isinstance(value, dict):
            return {"state":"unavailable"}
        if name in {"read_local_connector","authorize_local_connector","queue_local_connector","run_local_connector","revoke_local_connector"}:
            return self._local_connector(name,value)
        if name == "inspect_staged_source":
            return self._inspect_staged(value)
        if name == "retain_staged_source":
            return self._retain_staged(value)
        path = _private_file(self.workspace, "drafts-v1.sqlite3")
        if name == "discover_discard":
            choice = self._choice
            if choice is None or value.keys() != {"selection"} or value["selection"] != choice["selection"]:
                return {"state":"unavailable"}
            product = _existing_product(path)
            if product != choice["product"]:
                return {"state":"unavailable"}
            # Discard is about the stored copy, not the original folder. The
            # active picker choice supplies the captured root identity; a
            # removed or relocated original must not block local deletion.
            dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
            if dest.exists():
                with closing(sqlite3.connect(dest.absolute().as_uri() + "?mode=rw", uri=True)) as cx:
                    cx.execute("PRAGMA trusted_schema=OFF")
                    Staging(cx, initialize=False).discard_root(product, choice["key"])
            self._choice = None
            self._stop_connector("unselected")
            return {"state":"discarded"}
        if not path.exists():
            return {"state":"unavailable"}
        with closing(DraftStore(path)) as draft:
            product = draft.initial()["product"]

        if name == "discover_preview" and value.keys() == {"path"} and isinstance(value["path"], str):
            self._stop_connector("unselected")
            self._choice = None
            with owner_selected(value["path"]) as (root, key):
                rows, truncated = preview(root)
            selection = uuid4().hex
            self._choice = {"selection":selection, "path":value["path"], "key":key,
                            "product":product, "rows":rows, "batch":None, "truncated":truncated,
                            "staged":{},"reviewed":set()}
            return {"state":"preview", "selection":selection, "folder":Path(value["path"]).name,
                    "files":[{"file":row.path,"size":row.size,"state":row.state} for row in rows],
                    "file_limit":MAX_FILE, "total_limit":MAX_TOTAL, "truncated":truncated}

        choice = self._choice
        if (choice is None or value.keys() != {"selection"} or value["selection"] != choice["selection"]
                or product != choice["product"]):
            return {"state":"unavailable"}
        with owner_selected(choice["path"]) as (root, key):
            if key != choice["key"]:
                return {"state":"unavailable"}
            dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
            with closing(sqlite3.connect(dest)) as cx:
                stage = Staging(cx)
                if name == "discover_step" and not choice["truncated"]:
                    if choice["batch"] is None:
                        choice["batch"] = stage.pending(product, key, choice["rows"])
                        if choice["batch"] is None:
                            choice["batch"] = stage.begin(product, key, choice["rows"])
                    result = stage.resume(choice["batch"], product, key, root, limit=3, identify_staged=True)
                    for row in result["files"]:
                        digest = row.pop("_digest", None)
                        if digest is not None:
                            token = uuid4().hex
                            choice["staged"][token] = (row["file"], digest)
                            row["staged"] = token
                    return {"state":"staging", **result}
        return {"state":"unavailable"}
