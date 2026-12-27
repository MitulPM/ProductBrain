"""Owner-process integration contract; ordinary preflight only, no activation.

The serialized ordinary ApprovalOwner supplies exact approved evidence.
Only a separately verified recipient adapter can supply a live session and
nonblocking atomic transport release. No new authority or persistence layer.
Only review_without_recipient is supplied by workspace_service today; do not add a renderer
or environment-controlled session factory to make this available.
"""
import sqlite3
from threading import get_ident
from typing import Literal, TypedDict

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_passage_selection import PassageSelection,select_current_passage,read_candidate
    from . import protected_mcp_wire as wire
    from .protected_recipient_consent import ProtectedRecipientConsent, ProtectedSession, boot_seconds, PURPOSES, MAX_TTL, READ_FIELDS
    from .grant_store import Denied
else:
    from approval_owner import ApprovalOwner
    from approved_passage_selection import PassageSelection,select_current_passage,read_candidate
    import protected_mcp_wire as wire
    from protected_recipient_consent import ProtectedRecipientConsent, ProtectedSession, boot_seconds, PURPOSES, MAX_TTL, READ_FIELDS
    from grant_store import Denied

OWNER_ACTIONS=frozenset({"review_protected_passage","confirm_protected_passage","revoke_protected_passage"})
REVIEW_FIELDS=frozenset({"product","case_id","receipt","version","reference","start_line","end_line","purpose","ttl_seconds"})
UNAVAILABLE={"state":"unavailable"}


def _review_scope(owner,payload):
    """Same exact ordinary approval selection for blocked and live review."""
    if (not isinstance(owner,ApprovalOwner) or type(payload) is not dict
            or set(payload)!=REVIEW_FIELDS or type(payload["purpose"]) is not str
            or payload["purpose"] not in PURPOSES or type(payload["ttl_seconds"]) is not int
            or not 1<=payload["ttl_seconds"]<=MAX_TTL):
        return None
    return select_current_passage(owner,payload["product"],payload["case_id"],
        payload["receipt"],payload["version"],payload["reference"],
        payload["start_line"],payload["end_line"])


class RecipientUnavailableReview(TypedDict):
    state:Literal["recipient_unavailable"]
    recipient:None
    product:str
    case_id:str
    receipt:str
    version:int
    reference:str
    start_line:int
    end_line:int
    digest:str
    fields:list[str]
    purpose:str
    ttl_seconds:int


class UnavailableReview(TypedDict):
    state:Literal["unavailable"]


def review_without_recipient(owner,payload)->RecipientUnavailableReview|UnavailableReview:
    """Owner-only preflight; it can NEVER be confirmed or used as a grant.

    Invoke only on the existing authenticated serialized desktop owner route.
    Check exact currently approved bytes without returning them. No session,
    secret, review ID, grant ID or persistence. A live adapter must initiate its
    own separate review, not promote or replay this projection.
    """
    scope=_review_scope(owner,payload)
    if scope is None or read_candidate(owner,scope) is None:return {"state":"unavailable"}
    return {"state":"recipient_unavailable","recipient":None,
            "product":scope.product,"case_id":scope.case_id,"receipt":scope.receipt,
            "version":scope.version,"reference":scope.reference,
            "start_line":scope.start_line,"end_line":scope.end_line,
            "digest":scope.digest,"fields":list(READ_FIELDS),
            "purpose":payload["purpose"],"ttl_seconds":payload["ttl_seconds"]}


def prepare_mcp_boundary(owner,scope,session,send_verified_session):
    """Revalidate owner scope; build immutable binding and guarded release.

    Only a separately qualified root/session adapter may call this. The send
    callback is the existing trusted one nonblocking atomic transport release,
    not a caller-provided endpoint or deferred raw bytes. No grant, live
    recipient proof or ordinary route is created here.
    """
    if (not isinstance(owner,ApprovalOwner) or type(scope) is not PassageSelection
            or type(session) is not ProtectedSession or not callable(send_verified_session)
            or (session.workspace_binding,session.owner_session)!=(owner.workspace_binding,owner.session)
            or (scope.workspace_binding,scope.owner_session)!=(owner.workspace_binding,owner.session)):
        raise Denied()
    current=select_current_passage(owner,scope.product,scope.case_id,scope.receipt,scope.version,
                                   scope.reference,scope.start_line,scope.end_line)
    if current!=scope:raise Denied()
    try:binding=wire.Binding(scope.product,session.session_id)
    except ValueError:raise Denied() from None

    def guarded_release(actual,projection):
        if actual is not session:raise Denied()
        try:raw=wire.encode_passage(projection,scope.reference,scope.digest)
        except ValueError:raise Denied() from None
        # Called only inside existing consent deliver's final grant/revision
        # fences. Serialization and send stay in that guarded call.
        return send_verified_session(actual,raw) is True

    return wire.binding_bytes(binding),guarded_release


class ProtectedRecipientOwner:
    """Single ordinary owner loop; adapter is not a caller-selected principal.

    The constructor takes the existing owner DB and independently qualified
    native adapter callbacks. It does not open a store, issue a token, start
    a recipient or expose an operation in normal workspace_service.
    """
    def __init__(self,owner,db,resolve_verified_session,release_verified_session,*,now=boot_seconds):
        if not isinstance(owner,ApprovalOwner):raise Denied()
        self._owner=owner;self._thread=get_ident();self._key=object();self._closed=False
        self._resolve=resolve_verified_session
        self._consent=ProtectedRecipientConsent(owner,self._key,db,resolve_verified_session,
                                                release_verified_session,now=now)

    def _assert_owner(self):
        if self._closed or get_ident()!=self._thread:raise Denied()

    def action(self,name,payload):
        # Future existing authenticated desktop owner dispatcher only.
        # No renderer-provided session/principal/fields or secret.
        try:
            self._assert_owner()
            if name not in OWNER_ACTIONS or type(payload) is not dict:return dict(UNAVAILABLE)
            self._consent.reconcile(self._key)
            if name=="review_protected_passage":
                if set(payload)!=REVIEW_FIELDS:return dict(UNAVAILABLE)
                try:session=self._resolve()
                except Exception:return dict(UNAVAILABLE)
                if type(session) is not ProtectedSession:return dict(UNAVAILABLE)
                scope=_review_scope(self._owner,payload)
                if scope is None:return dict(UNAVAILABLE)
                return self._consent.prepare(self._key,scope,session,payload["purpose"],payload["ttl_seconds"])
            if name=="confirm_protected_passage" and set(payload)=={"review_id","choice"}:
                return self._consent.confirm(self._key,payload["review_id"],payload["choice"])
            if name=="revoke_protected_passage" and set(payload)=={"grant_id"}:
                return self._consent.revoke(self._key,payload["grant_id"])
        except (Denied,sqlite3.Error,OSError,LookupError,TypeError,ValueError):
            pass
        return dict(UNAVAILABLE)

    def receive(self,session,request):
        """Future broker only, after exact accepted kernel recipient identity.

        Keep prepare/fetch/release separate so owner revoke/selection change
        can invalidate a queued or in-flight explicit read. Opaque handle only.
        """
        self._assert_owner();self._consent.reconcile(self._key)
        return self._consent.begin_request(session,request)

    def fetch(self,handle):
        self._assert_owner();self._consent.reconcile(self._key)
        return self._consent.fetch(handle)

    def deliver(self,handle):
        self._assert_owner();self._consent.reconcile(self._key)
        return self._consent.deliver(handle)

    def abort(self,handle):
        self._assert_owner();self._consent.abort_read(handle)

    def authority_changed(self):
        """Call after an ordinary product/evidence/approval change or loss.

        Existing scope checks also run before every effect; no observer or
        additional background thread and no ability to silently renew.
        """
        self._assert_owner()
        return self._consent.reconcile(self._key)

    def close(self):
        """Owner shutdown must fence before its actual DB/peer close."""
        self._assert_owner()
        try:self._consent.stop(self._key)
        finally:self._closed=True
