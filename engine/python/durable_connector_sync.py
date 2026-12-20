"""Disposable PRB-072 durable sync core. No scheduler, provider or ordinary workspace caller."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from hmac import compare_digest
import json
from secrets import randbelow, token_hex
import sqlite3

if __package__:
    from .connector_contract import (MAX_CURSOR_BYTES, MAX_PAGE, Binding, Grant, ProviderPage, RateLimited,
                                    Rejected, Retryable, _binding, _bounded_text, _cancelled, _grant, normalize_page)
else:
    from connector_contract import (MAX_CURSOR_BYTES, MAX_PAGE, Binding, Grant, ProviderPage, RateLimited,
                                    Rejected, Retryable, _binding, _bounded_text, _cancelled, _grant, normalize_page)

MAX_ATTEMPTS = 5
MAX_RETRY_SECONDS = 120
MAX_SCAN_PAGES = 64
MAX_LEASE_SECONDS = 120
MAX_CLOCK = (1 << 62) - 121


class SyncUnavailable(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class Lease:
    scope: str
    authority: str
    token: str
    fence: int
    until: int
    page: int
    cursor: str | None = field(repr=False)


@dataclass(frozen=True)
class SyncResult:
    state: str
    last_good_at: int | None
    retry_at: int | None = None
    new_revisions: int = 0


def _wire(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def _digest(value):
    return sha256(_wire(value).encode("utf-8")).hexdigest()


def _scope(binding):
    if not _binding(binding):
        raise SyncUnavailable("Connector sync is unavailable.")
    return _digest(asdict(binding))


def _authority(grant):
    return _digest([grant.id,grant.generation,grant.expires_at,sorted(grant.fields)])


def _cursor_check(scope,authority,page,cursor,complete):
    return _digest([1,scope,authority,page,cursor,bool(complete)])


def _clock(now):
    return type(now) is int and 0 <= now <= MAX_CLOCK


def _active(binding,grant,read_grant,clock):
    try:
        now = clock()
        return now if _clock(now) and _grant(grant,binding,now) and read_grant() == grant else None
    except Exception:
        return None


DDL = """
CREATE TABLE IF NOT EXISTS fixture_sync_lane (
 scope TEXT PRIMARY KEY, authority TEXT NOT NULL, generation INTEGER NOT NULL,
 page INTEGER NOT NULL, cursor TEXT, cursor_check TEXT NOT NULL, complete INTEGER NOT NULL,
 state TEXT NOT NULL, paused INTEGER NOT NULL, fence INTEGER NOT NULL,
 lease TEXT, lease_until INTEGER, last_good_at INTEGER, failures INTEGER NOT NULL, retry_at INTEGER
);
CREATE TABLE IF NOT EXISTS fixture_sync_cursors (
 scope TEXT NOT NULL, authority TEXT NOT NULL, cursor_digest TEXT NOT NULL,
 PRIMARY KEY(scope,authority,cursor_digest)
);
CREATE TABLE IF NOT EXISTS fixture_sync_deliveries (
 scope TEXT NOT NULL, authority TEXT NOT NULL, source TEXT NOT NULL, version TEXT NOT NULL,
 exact TEXT NOT NULL, PRIMARY KEY(scope,authority,source,version)
);
CREATE TABLE IF NOT EXISTS fixture_sync_heads (
 scope TEXT NOT NULL, authority TEXT NOT NULL, source TEXT NOT NULL, ordinal INTEGER NOT NULL, content TEXT NOT NULL,
 PRIMARY KEY(scope,authority,source)
);
CREATE TABLE IF NOT EXISTS fixture_sync_revisions (
 scope TEXT NOT NULL, authority TEXT NOT NULL, source TEXT NOT NULL, ordinal INTEGER NOT NULL,
 provider_revision TEXT NOT NULL, payload TEXT NOT NULL, observed_at INTEGER, recorded_at INTEGER NOT NULL,
 PRIMARY KEY(scope,authority,source,ordinal)
);
"""


class DisposableSync:
    def __init__(self, db):
        # Explicit isolated SQLite handoff. No default filename, ordinary
        # database discovery or production schema/init registration.
        if not isinstance(db,sqlite3.Connection) or db.in_transaction:
            raise SyncUnavailable("A disposable sync store is required.")
        self._db = db
        self._db.executescript(DDL)

    @contextmanager
    def _write(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    def _lane(self,scope):
        row = self._db.execute(
            "SELECT authority,generation,page,cursor,cursor_check,complete,state,paused,fence,lease,"
            "lease_until,last_good_at,failures,retry_at FROM fixture_sync_lane WHERE scope=?",(scope,)).fetchone()
        return None if row is None else dict(zip(("authority","generation","page","cursor","cursor_check","complete",
            "state","paused","fence","lease","lease_until","last_good_at","failures","retry_at"),row,strict=True))

    def configure(self,binding,grant,read_grant,clock):
        """Explicit private setup. A new grant never inherits the old cursor."""
        key = _scope(binding)
        now = _active(binding,grant,read_grant,clock)
        if now is None or grant.generation>MAX_CLOCK:
            raise SyncUnavailable("The connector is not authorized.")
        authority = _authority(grant)
        with self._write():
            if _active(binding,grant,read_grant,clock) is None:
                raise SyncUnavailable("The connector is not authorized.")
            previous = self._lane(key)
            if previous is not None:
                if previous["authority"]==authority:
                    return
                if previous["generation"]>=grant.generation:
                    raise SyncUnavailable("An older or incompatible grant cannot replace this checkpoint.")
            fence = 0 if previous is None else previous["fence"]+1
            self._db.execute(
                """INSERT INTO fixture_sync_lane VALUES(?,?,?,0,NULL,?,0,'not_checked',0,?,NULL,NULL,NULL,0,NULL)
                   ON CONFLICT(scope) DO UPDATE SET authority=excluded.authority,generation=excluded.generation,
                     page=0,cursor=NULL,cursor_check=excluded.cursor_check,complete=0,state='not_checked',
                     paused=0,fence=excluded.fence,lease=NULL,lease_until=NULL,last_good_at=NULL,failures=0,retry_at=NULL""",
                (key,authority,grant.generation,_cursor_check(key,authority,0,None,False),fence))

    @staticmethod
    def _result(row, state=None, revisions=0):
        return SyncResult(state or row["state"],row["last_good_at"],row["retry_at"],revisions)

    def status(self,binding,grant,read_grant,clock):
        scope = _scope(binding)
        if _active(binding,grant,read_grant,clock) is None:
            return SyncResult("unavailable",None)
        row = self._lane(scope)
        if row is None or row["authority"]!=_authority(grant):
            return SyncResult("unavailable",None)
        return self._result(row,"paused" if row["paused"] else None)

    def pause(self,binding,grant,read_grant,clock):
        return self._operator(binding,grant,read_grant,clock,False)

    def resume(self,binding,grant,read_grant,clock):
        """Resume explicit operator pause; exhaustion and corruption need review."""
        return self._operator(binding,grant,read_grant,clock,True)

    def _operator(self,binding,grant,read_grant,clock,resume):
        scope = _scope(binding)
        if _active(binding,grant,read_grant,clock) is None:
            return SyncResult("unavailable",None)
        with self._write():
            row = self._lane(scope)
            if row is None or row["authority"]!=_authority(grant):
                return SyncResult("unavailable",None)
            if _active(binding,grant,read_grant,clock) is None:
                return SyncResult("unavailable",None)
            if resume and (row["state"] in ("provider_stale","reset_required","revoked","retry_exhausted")):
                return self._result(row)
            # A pause never discards cooldown or checkpoint and kills an
            # outstanding worker's fence without waiting on the provider.
            self._db.execute("UPDATE fixture_sync_lane SET paused=?,fence=fence+1,lease=NULL,lease_until=NULL WHERE scope=?",
                             (int(not resume),scope))
            return self._result(row,None if resume else "paused")

    def _acquire(self,scope,authority,ttl,active):
        with self._write():
            row = self._lane(scope)
            now = active()
            if now is None or row is None or row["authority"]!=authority:
                return SyncResult("unavailable",None)
            if row["paused"]:
                return self._result(row,"paused")
            if row["state"] in ("provider_stale","reset_required","revoked","retry_exhausted"):
                return self._result(row)
            if row["lease"] is not None and (not isinstance(row["lease"],str) or type(row["lease_until"]) is not int):
                self._db.execute("UPDATE fixture_sync_lane SET state='reset_required',lease=NULL,lease_until=NULL WHERE scope=?",(scope,))
                return self._result(row,"reset_required")
            if row["lease"] is not None and row["lease_until"]>now:
                return self._result(row,"leased")
            if row["retry_at"] is not None and row["retry_at"]>now:
                return self._result(row,"cooldown")
            if (type(row["page"]) is not int or not 0<=row["page"]<=MAX_SCAN_PAGES or row["complete"] not in (0,1)
                    or (row["cursor"] is not None and not _bounded_text(row["cursor"],MAX_CURSOR_BYTES))
                    or (row["cursor"] is not None and row["complete"])
                    or (row["cursor"] is None and row["page"] and not row["complete"])
                    or not isinstance(row["cursor_check"],str)
                    or not compare_digest(row["cursor_check"],_cursor_check(scope,authority,row["page"],row["cursor"],row["complete"]))):
                self._db.execute("UPDATE fixture_sync_lane SET state='reset_required',lease=NULL,lease_until=NULL WHERE scope=?",(scope,))
                return self._result(row,"reset_required")
            if row["complete"]:
                return self._result(row,"current")
            if row["page"]>=MAX_SCAN_PAGES:
                self._db.execute("UPDATE fixture_sync_lane SET state='reset_required',lease=NULL,lease_until=NULL WHERE scope=?",(scope,))
                return self._result(row,"reset_required")
            if row["last_good_at"] is not None and row["last_good_at"]>now:
                return self._result(row,"clock_invalid")
            lease = Lease(scope,authority,token_hex(16),row["fence"]+1,now+ttl,row["page"],row["cursor"])
            self._db.execute("UPDATE fixture_sync_lane SET lease=?,lease_until=?,fence=? WHERE scope=?",
                             (lease.token,lease.until,lease.fence,scope))
            return lease

    @staticmethod
    def _held(row,lease,now):
        return (row is not None and row["authority"]==lease.authority and not row["paused"] and
                row["fence"]==lease.fence and row["lease"]==lease.token and row["lease_until"]==lease.until and
                row["page"]==lease.page and row["cursor"]==lease.cursor and lease.until>now)

    def _end(self,lease,state,clock,active,*,failure=None,jitter=None):
        with self._write():
            row = self._lane(lease.scope)
            try:
                now = clock()
            except Exception:
                return SyncResult("unavailable",None)
            authorized = active() is not None
            if not _clock(now) or not self._held(row,lease,now):
                return SyncResult("lease_lost" if authorized else "revoked",None)
            if not authorized:
                state="revoked"
            failures,retry_at = row["failures"],row["retry_at"]
            if state=="transient":
                failures+=1
                retry_at=None
                hint = failure.retry_after if isinstance(failure,RateLimited) else 0
                base = 2 ** failures
                half = max(1,base//2)
                try:
                    delta = jitter(half)
                except Exception:
                    delta = None
                if (failures>=MAX_ATTEMPTS or type(hint) is not int or not (1 if isinstance(failure,RateLimited) else 0)<=hint<=MAX_RETRY_SECONDS
                        or type(delta) is not int or not 0<=delta<half):
                    state="retry_exhausted"
                else:
                    retry_at=now+max(hint,min(MAX_RETRY_SECONDS,base+delta))
                    state="cooldown"
            if state in ("revoked","provider_stale","reset_required"):
                retry_at=None
            self._db.execute(
                "UPDATE fixture_sync_lane SET state=?,failures=?,retry_at=?,lease=NULL,lease_until=NULL WHERE scope=?",
                (state,failures,retry_at,lease.scope))
            row["retry_at"]=retry_at
            if state=="revoked":
                return SyncResult("revoked",None)
            return self._result(row,state)

    def _commit(self,lease,events,page,active,cancelled,before_commit):
        with self._write():
            row = self._lane(lease.scope)
            now = active()
            if now is None:
                raise SyncUnavailable("revoked")
            if not self._held(row,lease,now):
                raise SyncUnavailable("lease_lost")
            if _cancelled(cancelled):
                raise SyncUnavailable("cancelled")
            try:
                sealed = compare_digest(row["cursor_check"],_cursor_check(lease.scope,lease.authority,lease.page,lease.cursor,row["complete"]))
            except (TypeError,ValueError):
                sealed = False
            if not sealed:
                raise Rejected()
            following = page.next_cursor
            if following is not None:
                next_digest = _digest(following)
                if following==lease.cursor or self._db.execute(
                        "SELECT 1 FROM fixture_sync_cursors WHERE scope=? AND authority=? AND cursor_digest=?",
                        (lease.scope,lease.authority,next_digest)).fetchone():
                    raise Rejected()
                self._db.execute("INSERT INTO fixture_sync_cursors VALUES(?,?,?)",(lease.scope,lease.authority,next_digest))
            revisions = 0
            for event in events:
                source = event.provider_source
                version = event.provider_revision
                exact = _digest([event.state,event.observed_at,event.fields])
                content = _digest([event.state,event.fields])
                key = (lease.scope,lease.authority,source)
                seen = self._db.execute("SELECT exact FROM fixture_sync_deliveries WHERE scope=? AND authority=? AND source=? AND version=?",
                                        (*key,version)).fetchone()
                if seen is not None:
                    if seen[0]!=exact:
                        raise Rejected()
                    continue
                self._db.execute("INSERT INTO fixture_sync_deliveries VALUES(?,?,?,?,?)",(*key,version,exact))
                head = self._db.execute("SELECT ordinal,content FROM fixture_sync_heads WHERE scope=? AND authority=? AND source=?",
                                        key).fetchone()
                if head is not None and head[1]==content:
                    continue
                ordinal = 1 if head is None else head[0]+1
                payload = _wire({"state":event.state,"fields":event.fields})
                self._db.execute("INSERT INTO fixture_sync_revisions VALUES(?,?,?,?,?,?,?,?)",
                                 (*key,ordinal,version,payload,event.observed_at,event.recorded_at))
                self._db.execute("""INSERT INTO fixture_sync_heads VALUES(?,?,?,?,?)
                    ON CONFLICT(scope,authority,source) DO UPDATE SET ordinal=excluded.ordinal,content=excluded.content""",
                    (*key,ordinal,content))
                revisions += 1
            # Fixture failpoint: no provider operations and no row updates
            # are allowed after the final authority/lease/cancel fence.
            before_commit()
            final = active()
            if final is None:
                raise SyncUnavailable("revoked")
            if not self._held(self._lane(lease.scope),lease,final) or final<now:
                raise SyncUnavailable("lease_lost")
            if _cancelled(cancelled):
                raise SyncUnavailable("cancelled")
            state = "current" if page.complete else "partial"
            count = lease.page+1
            self._db.execute("""UPDATE fixture_sync_lane SET page=?,cursor=?,cursor_check=?,complete=?,state=?,
                last_good_at=?,failures=0,retry_at=NULL,lease=NULL,lease_until=NULL WHERE scope=?""",
                (count,following,_cursor_check(lease.scope,lease.authority,count,following,page.complete),
                 int(page.complete),state,final,lease.scope))
            return SyncResult(state,final,None,revisions)

    def advance(self,adapter,binding,grant,read_grant,clock,*,limit=MAX_PAGE,ttl=30,
                cancelled=lambda:False,jitter=randbelow,before_commit=lambda:None):
        """One bounded page. No automated retry, wait, scheduling or outbound implementation."""
        key = _scope(binding)
        if type(limit) is not int or not 1<=limit<=MAX_PAGE or type(ttl) is not int or not 1<=ttl<=MAX_LEASE_SECONDS:
            raise SyncUnavailable("Connector sync request is outside bounds.")
        def active():
            return _active(binding,grant,read_grant,clock)
        if active() is None:
            return SyncResult("unavailable",None)
        if _cancelled(cancelled):
            return SyncResult("cancelled",None)
        if grant.generation>MAX_CLOCK:
            return SyncResult("unavailable",None)
        authority = _authority(grant)
        try:
            lease = self._acquire(key,authority,ttl,active)
        except sqlite3.Error:
            return SyncResult("storage_unavailable",None)
        if isinstance(lease,SyncResult):
            return lease
        def end(state,failure=None):
            try:
                return self._end(lease,state,clock,active,failure=failure,jitter=jitter)
            except sqlite3.Error:
                return SyncResult("storage_unavailable",None)
        try:
            if _cancelled(cancelled) or active() is None:
                return end("cancelled")
            if adapter.probe()!=binding.identity:
                return end("provider_stale")
            now = active()
            if _cancelled(cancelled) or now is None:
                return end("cancelled")
            if not self._held(self._lane(key),lease,now):
                return SyncResult("lease_lost",None)
            raw = adapter.fetch_page(binding.identity,lease.cursor,limit)
            if _cancelled(cancelled) or active() is None:
                return end("cancelled")
            if not isinstance(raw,ProviderPage) or raw.identity!=binding.identity or adapter.probe()!=binding.identity:
                return end("provider_stale")
            recorded = active()
            if recorded is None or _cancelled(cancelled):
                return end("cancelled")
            if not isinstance(raw.records,tuple) or len(raw.records)>limit:
                return end("provider_stale")
            events = normalize_page(binding,grant,raw,recorded_at=recorded)
            return self._commit(lease,events,raw,active,cancelled,before_commit)
        except (Retryable,RateLimited) as failure:
            return end("cancelled" if _cancelled(cancelled) else "transient",failure)
        except Rejected:
            return end("provider_stale")
        except sqlite3.Error:
            return end("storage_unavailable")
        except SyncUnavailable as error:
            return SyncResult("lease_lost",None) if str(error)=="lease_lost" else end("cancelled")
        except Exception:
            return end("provider_stale")
