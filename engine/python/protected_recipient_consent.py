"""Owner-private protected consent, unwired until real native recipient proof.

No renderer/agent operation, host launch, token export, provider or new DB
schema. Existing owner serializes this core; a future independently verified
native adapter must supply live exact session resolution and atomic release.
Only synthetic tests currently call this class.
"""
from dataclasses import dataclass
from secrets import token_hex
import re
import sqlite3
from threading import RLock
import time

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_passage_selection import PassageSelection, select_current_passage, read_candidate
    from .grant_store import GrantStore, Denied
else:
    from approval_owner import ApprovalOwner
    from approved_passage_selection import PassageSelection, select_current_passage, read_candidate
    from grant_store import GrantStore, Denied

READ_FIELDS=("bytes","reference")
RECIPIENTS=frozenset({"codex","claude-code"})
PURPOSES=frozenset({"implement_reviewed_change","verify_reviewed_behavior"})
ID=re.compile(r"[a-f0-9]{32}\Z")
REVIEW_TTL=60
MAX_TTL=900


def require(ok):
    if not ok:raise Denied()


def boot_seconds():
    try:return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1_000_000_000
    except (AttributeError,OSError):raise Denied() from None


@dataclass(frozen=True,eq=False)
class ProtectedSession:
    """Opaque live object issued only by the future verified native adapter.

    Identity, not equal-looking fields, binds the actual process/incarnation.
    The resolver must independently revalidate current kernel peer/session
    before every return; constructing this object is not protection proof.
    """
    recipient:str
    session_id:str
    workspace_binding:str
    owner_session:str

    def __post_init__(self):
        require(self.recipient in RECIPIENTS and all(type(v) is str and ID.fullmatch(v)
                for v in (self.session_id,self.workspace_binding,self.owner_session)))

    @property
    def principal(self):
        return "protected-"+self.recipient+"-"+self.session_id


@dataclass(frozen=True,eq=False)
class _Review:
    id:str
    scope:PassageSelection
    session:ProtectedSession
    purpose:str
    ttl:int
    expires:int


@dataclass(frozen=True,eq=False)
class _Active:
    review:_Review
    grant:dict


@dataclass(frozen=True,eq=False)
class _Read:
    handle:object
    active:_Active
    lease:object


class ProtectedRecipientConsent:
    """One reviewed exact passage and one outstanding read, fail closed.

    This class is not the transport. owner_key, DB and both adapter callbacks
    are trusted internal owner dependencies, never a deserialized packet.
    No ordinary owner route exists until native host authorization is proven.
    """
    def __init__(self,owner,owner_key,db,resolve_session,release_exact,*,now=boot_seconds):
        require(isinstance(owner,ApprovalOwner) and owner_key is not None and callable(resolve_session)
                and callable(release_exact) and callable(now))
        self._owner=owner;self._key=owner_key;self._db=db
        self._resolve=resolve_session;self._release=release_exact;self._clock=now
        self._lock=RLock();self._last=None;self._clock_failed=False
        self._store=None;self._review=None;self._active=None;self._read=None;self._result=None

    def _now(self):
        try:value=self._clock()
        except Exception:value=None
        if (self._clock_failed or type(value) is not int or not 0<=value<2**53-3600
                or self._last is not None and value<self._last):
            self._clock_failed=True
            raise Denied()
        self._last=value
        return value

    def _authorized_owner(self,key):require(key is self._key)

    def _current_session(self,session):
        try:current=self._resolve()
        except Exception:raise Denied() from None
        require(type(session) is ProtectedSession and session.workspace_binding==self._owner.workspace_binding
                and session.owner_session==self._owner.session and current is session)

    def _current_scope(self,scope):
        require(type(scope) is PassageSelection)
        require(select_current_passage(self._owner,scope.product,scope.case_id,scope.receipt,scope.version,
                    scope.reference,scope.start_line,scope.end_line)==scope)

    def _current_review(self,review):
        self._current_session(review.session)
        self._current_scope(review.scope)

    def prepare(self,key,scope,session,purpose,ttl):
        with self._lock:
            self._authorized_owner(key)
            require(self._active is None and self._read is None and purpose in PURPOSES
                    and type(ttl) is int and 1<=ttl<=MAX_TTL)
            self._current_session(session);self._current_scope(scope)
            require(read_candidate(self._owner,scope) is not None)
            review=_Review(token_hex(16),scope,session,purpose,ttl,self._now()+REVIEW_TTL)
            # Only the latest prepared review is confirmable; no journal
            # initialization, token, raw evidence or recipient action.
            self._review=review
            return {"state":"review_required","review_id":review.id,"recipient":session.recipient,
                    "product":scope.product,"case_id":scope.case_id,"receipt":scope.receipt,"version":scope.version,
                    "reference":scope.reference,"start_line":scope.start_line,"end_line":scope.end_line,
                    "digest":scope.digest,"fields":list(READ_FIELDS),"purpose":purpose,"ttl_seconds":ttl}

    def confirm(self,key,review_id,choice):
        with self._lock:
            self._authorized_owner(key)
            review=self._review
            require(review is not None and review.id==review_id and choice in ("approve_selected","decline"))
            # Consume before any potentially stale read. Rejected guesses do
            # not turn old previews into authorized retries.
            self._review=None
            if choice=="decline":return {"state":"declined"}
            require(self._active is None and self._read is None and self._now()<review.expires)
            self._current_review(review)
            require(read_candidate(self._owner,review.scope) is not None)
            self._current_review(review)
            require(self._now()<review.expires)
            if self._store is None:
                self._store=GrantStore(self._db,self._owner.session,self._key,now=self._now)
            scope=review.scope
            grant=self._store.issue(self._key,review.session.principal,scope.product,scope.reference,READ_FIELDS,review.ttl)
            self._active=_Active(review,grant)
            try:
                self._current_review(review)
                require(self._now()<review.expires)
            except BaseException:
                self._retire()
                raise
            return {"state":"issued","grant_id":grant["id"],"expires":grant["expires"]}

    def _retire(self):
        # Clear volatile authority first, even if durable revoke fails.
        active,self._active=self._active,None
        self._read=self._result=self._review=None
        if active is not None:self._store.revoke(self._key,active.grant["id"])

    def revoke(self,key,grant_id):
        with self._lock:
            self._authorized_owner(key)
            require(self._active is not None and self._active.grant["id"]==grant_id)
            self._retire()
            return {"state":"revoked"}

    def stop(self,key):
        with self._lock:
            self._authorized_owner(key);self._retire()

    def reconcile(self,key):
        """Owner lifecycle tick, no new grant or restored recipient authority."""
        with self._lock:
            self._authorized_owner(key)
            if self._review is not None:
                try:
                    require(self._now()<self._review.expires)
                    self._current_review(self._review)
                except Denied:self._review=None
            active=self._active
            if active is None:return False
            try:
                self._current_review(active.review)
                scope=active.review.scope
                self._store.authorize(active.grant["token"],active.review.session.principal,
                                      scope.product,"read_evidence",scope.reference,READ_FIELDS)
            except (Denied,sqlite3.Error,OSError):
                self._retire()
                return False
            return True

    def begin_request(self,session,request):
        # Exact authenticated transport operation; no caller token or
        # principal and no implicit narrowing/widening via packet fields.
        with self._lock:
            active=self._active
            require(active is not None and type(request) is dict and
                    set(request)=={"operation","product","reference","fields"} and
                    request["operation"]=="read_evidence" and
                    request["product"]==active.review.scope.product and
                    type(request["fields"]) is list and request["fields"]==list(READ_FIELDS))
            return self.begin_read(session,request["reference"],READ_FIELDS)

    def begin_read(self,session,reference,fields):
        # Only trusted adapter calls with actual independently authenticated
        # session object; no token or principal supplied by recipient.
        with self._lock:
            active=self._active
            require(active is not None and self._read is None and session is active.review.session
                    and reference==active.review.scope.reference and fields==READ_FIELDS)
            self._current_review(active.review)
            scope=active.review.scope
            lease=self._store.authorize(active.grant["token"],session.principal,scope.product,
                                        "read_evidence",scope.reference,READ_FIELDS)
            self._read=_Read(object(),active,lease)
            # The adapter receives only an opaque identity, never the
            # active grant/lease object or owner-held bearer.
            return self._read.handle

    def _bound(self,handle):
        read=self._read
        require(read is not None and handle is read.handle and read.active is self._active)
        self._current_review(read.active.review)
        self._store.require_current(read.lease)
        return read

    def fetch(self,handle):
        with self._lock:
            require(self._result is None)
            # Owner DB write reservation serializes revoke through exact
            # read admission; no external fetch or arbitrary callback.
            try:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    read=self._bound(handle)
                    result=read_candidate(self._owner,read.active.review.scope)
                    require(type(result) is dict and set(result)==set(READ_FIELDS))
                    self._bound(handle)
                    self._result=result
                finally:self._db.rollback()
            except (sqlite3.Error,OSError):raise Denied() from None
            # No raw passage escapes the owner before final delivery.
            return True

    def deliver(self,handle):
        with self._lock:
            require(self._read is not None and handle is self._read.handle and self._result is not None)
            result=self._result;self._result=None
            try:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    read=self._bound(handle)
                    projection=self._store.deliver(read.lease,result)
                    require(set(projection)==set(READ_FIELDS))
                    self._bound(handle)
                    # Trusted adapter must perform ONE nonblocking atomic
                    # send to this exact revalidated session or refuse. Never
                    # hand bytes back to a caller for a later unguarded send.
                    require(self._release(read.active.review.session,projection) is True)
                finally:self._db.rollback()
            except (sqlite3.Error,OSError):raise Denied() from None
            finally:self._read=None
            return True

    def abort_read(self,handle):
        with self._lock:
            require(self._read is not None and handle is self._read.handle)
            self._read=self._result=None
