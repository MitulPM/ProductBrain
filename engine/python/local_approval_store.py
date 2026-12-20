"""Versioned decision journal for an already authenticated, single local owner.

The host must serialize this API and draft/evidence mutations in the same
workspace owner. observe() is trusted engine code, not renderer/agent input.
An observation attests the currently selected immutable draft and permitted
source bytes, including the latest explicit source revision. No migration,
automatic approval, outbound grant or filesystem source resolution here.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import sqlite3
from uuid import uuid4


class InvalidApproval(ValueError):
    pass


class StaleApproval(InvalidApproval):
    pass


def _require(test, message):
    if not test:
        raise InvalidApproval(message)


def _exact(data, keys):
    _require(type(data) is dict and set(data) == set(keys), "Unexpected or missing review fields.")


def _hex(value, width=32):
    _require(isinstance(value,str) and re.fullmatch(f"[a-f0-9]{{{width}}}",value), "Invalid identity.")
    return value


def _text(value, cap=2048):
    _require(isinstance(value,str) and 0 < len(value) <= cap and value.strip() and "\0" not in value,
             "Provide bounded nonempty wording.")
    return value


def _utc(value):
    _require(isinstance(value,str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z",value),
             "Use an explicit UTC timestamp.")
    try:
        return datetime.fromisoformat(value[:-1]+"+00:00")
    except ValueError as exc:
        raise InvalidApproval("Invalid UTC timestamp.") from exc


def _json(value):
    try:
        data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",",":"), allow_nan=False)
        _require(len(data.encode("utf-8")) <= 65536, "Approval record is too large.")
        return data
    except (UnicodeError, TypeError, OverflowError, RecursionError, ValueError) as exc:
        raise InvalidApproval("Approval record cannot be encoded.") from exc


def _digest(value):
    return sha256(_json(value).encode("utf-8")).hexdigest()


def _disclosure(data):
    _exact(data, ("state","items"))
    state,items=data["state"],data["items"]
    _require(state in ("recorded","none","unknown") and type(items) is list
             and len(items) <= 16 and bool(items) == (state=="recorded"),
             "Distinguish recorded, explicitly none and unknown.")
    for item in items:
        _text(item)


def _metadata(data):
    _exact(data, ("conditions","outcome","protections","exclusions","questions","effective_from","effective_end"))
    groups=data["conditions"]
    _require(type(groups) is list and 1 <= len(groups) <= 8,"Select explicit alternatives of customer conditions.")
    for group in groups:
        _require(type(group) is dict and 1 <= len(group) <= 6 and set(group) <=
                 {"role","plan","region","enrollment","entitlement","timing","condition"}, "Invalid condition group.")
        for value in group.values():
            _text(value,2048 if "condition" in group else 256)
    _text(data["outcome"])
    for key in ("protections","exclusions","questions"):
        _disclosure(data[key])
    start=_utc(data["effective_from"])
    end=data["effective_end"]
    _require(type(end) is dict and end.get("state") in ("open","unknown","at"),"Ongoing and unknown are distinct.")
    _exact(end, ("state","at") if end["state"]=="at" else ("state",))
    if end["state"]=="at":
        _require(_utc(end["at"])>start,"The effective interval must be nonempty.")


def _observation(data):
    _exact(data, ("product","draft","case_id","draft_revision","draft_receipt","draft_digest",
                  "incarnation","evidence_generation","pins","draft_case"))
    for key in ("product","draft","case_id","draft_receipt","incarnation"):
        _hex(data[key])
    _hex(data["draft_digest"],64)
    _require(type(data["draft_revision"]) is int and 0 < data["draft_revision"] < 2**63,"Invalid saved draft revision.")
    _hex(data["evidence_generation"],64)
    _exact(data["draft_case"], ("name","condition","outcome"))
    for value in data["draft_case"].values():
        _text(value)
    pins=data["pins"]
    _require(type(pins) is list and 1 <= len(pins) <= 16,"Choose at least one exact evidence passage.")
    locators=set()
    for pin in pins:
        _exact(pin, ("source_id","reference","start_line","end_line","digest","source_head"))
        _hex(pin["source_id"]); _hex(pin["digest"],64)
        for key in ("reference","source_head"):
            _require(isinstance(pin[key],str) and re.fullmatch(r"[a-f0-9]{32}#text",pin[key]),"Invalid evidence revision.")
        _require(pin["source_head"]==pin["reference"],"The cited revision was superseded.")
        start,end=pin["start_line"],pin["end_line"]
        _require((start is None and end is None) or (type(start) is int and type(end) is int
                 and 1<=start<=end<=20000),"Invalid exact line range.")
        locator=(pin["reference"],start,end)
        _require(locator not in locators,"A passage may appear only once.")
        locators.add(locator)


class LocalApprovalStore:
    POLICY_VERSION = "owner-baseline-v1"

    def __init__(self, db, *, principal, observe, clock=None, review_session=None, observe_accepted=None, request_binding=None, read_only=False):
        # principal is supplied by the authenticated owner service.
        self.db=db
        self.principal=_text(principal,128)
        self.observe=observe
        self.observe_accepted=observe_accepted
        self.request_binding=_hex(request_binding,64) if request_binding is not None else None
        self.review_session=_hex(review_session) if review_session is not None else None
        self.clock=clock or (lambda: datetime.now(timezone.utc))
        if read_only:
            _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported approval store schema.")
            return
        with self._transaction():
            version=db.execute("PRAGMA user_version").fetchone()[0]
            if version==0:
                _require(not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone(),"Not a new approval store.")
                db.execute("""CREATE TABLE approvals (
                    product TEXT NOT NULL, case_id TEXT NOT NULL, version INTEGER NOT NULL,
                    receipt TEXT NOT NULL UNIQUE, attempt TEXT NOT NULL, selection TEXT NOT NULL,
                    recorded TEXT NOT NULL, starts TEXT NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY(product,case_id,version), UNIQUE(product,case_id,attempt)
                ) WITHOUT ROWID""")
                db.execute("CREATE INDEX approvals_recorded ON approvals(product,case_id,recorded,starts,version)")
                db.execute("PRAGMA user_version=1")
            else:
                _require(version==1,"Unsupported approval store schema.")

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _selection(self, product, case_id, metadata):
        _metadata(metadata)
        basis=self.observe(product,case_id)
        _observation(basis)
        _require((basis["product"],basis["case_id"])==(product,case_id),"Observation is outside the exact case.")
        return {"basis":basis,"metadata":metadata,"principal":self.principal,
                "choice":"approve_selected","policy":self.POLICY_VERSION,"review_session":self.review_session,"request_binding":self.request_binding}

    def _head(self, product, case_id):
        return self.db.execute("""SELECT version, receipt, recorded FROM approvals
            WHERE product=? AND case_id=? ORDER BY version DESC LIMIT 1""",(product,case_id)).fetchone()

    def prepare(self, product, case_id, metadata):
        product,case_id=_hex(product),_hex(case_id)
        with self._transaction():
            selected=self._selection(product,case_id,metadata)
            head=self._head(product,case_id)
            if head:
                prior=json.loads(self.db.execute("SELECT body FROM approvals WHERE product=? AND case_id=? AND version=?",
                     (product,case_id,head[0])).fetchone()[0])
                if all(prior.get(key)==selected[key] for key in ("basis","metadata","principal","policy")):
                    return {"state":"recorded","receipt":head[1],"version":head[0],"recorded_at":head[2]}
            selected["prior_receipt"]=head[1] if head else None
            return {"state":"review_required","review_digest":_digest(selected),"selection":selected}

    def receipt(self, product, case_id, attempt):
        """Recover an already committed receipt without replaying effects."""
        product,case_id,attempt=_hex(product),_hex(case_id),_hex(attempt)
        row=self.db.execute("""SELECT receipt,version,recorded,body FROM approvals
            WHERE product=? AND case_id=? AND attempt=?""",(product,case_id,attempt)).fetchone()
        if row is None:
            return None
        body=json.loads(row[3])
        return {"state":"recorded","receipt":row[0],"version":row[1],"recorded_at":row[2]} if body["principal"]==self.principal else None

    def approve(self, product, case_id, *, choice, attempt, review_digest, metadata):
        product,case_id,attempt=_hex(product),_hex(case_id),_hex(attempt)
        _hex(review_digest,64)
        _metadata(metadata)
        _require(choice=="approve_selected","No implicit approval.")
        with self._transaction():
            existing=self.db.execute("""SELECT receipt,version,recorded,selection,body FROM approvals
                WHERE product=? AND case_id=? AND attempt=?""",(product,case_id,attempt)).fetchone()
            if existing:
                body=json.loads(existing[4])
                _require(existing[3]==review_digest and body["metadata"]==metadata
                         and body["principal"]==self.principal and body["request_binding"]==self.request_binding,"Attempt belongs to another reviewed selection.")
                # A lost reply recovers the historical receipt, never new authority.
                return {"state":"recorded","receipt":existing[0],"version":existing[1],"recorded_at":existing[2]}
            head=self._head(product,case_id)
            try:
                selected=self._selection(product,case_id,metadata)
            except InvalidApproval as exc:
                raise StaleApproval("Evidence or case is no longer eligible for this review.") from exc
            selected["prior_receipt"]=head[1] if head else None
            if _digest(selected)!=review_digest:
                raise StaleApproval("The case, evidence or prior decision changed. Review again.")
            now=self.clock()
            _require(isinstance(now,datetime) and now.tzinfo is not None,"Owner service requires a trusted clock.")
            recorded=now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
            _require(head is None or _utc(recorded)>=_utc(head[2]),"Clock moved behind the latest recorded decision.")
            receipt,version=uuid4().hex,(head[0]+1 if head else 1)
            self.db.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?)",
                (product,case_id,version,receipt,attempt,review_digest,recorded,
                 _utc(metadata["effective_from"]).isoformat(timespec="microseconds"),_json(selected)))
            return {"state":"recorded","receipt":receipt,"version":version,"recorded_at":recorded}

    def read(self, product, case_id, recorded_at, effective_at):
        """Return active, unavailable, unknown or inapplicable without fallback."""
        product,case_id=_hex(product),_hex(case_id)
        cutoff=_utc(recorded_at).isoformat(timespec="microseconds").replace("+00:00","Z")
        at=_utc(effective_at)
        row=self.db.execute("""SELECT receipt,version,recorded,body FROM approvals
            WHERE product=? AND case_id=? AND recorded<=? AND starts<=? ORDER BY version DESC LIMIT 1""",
            (product,case_id,cutoff,at.isoformat(timespec="microseconds"))).fetchone()
        if row is None:
            return {"state":"unavailable"}
        body=json.loads(row[3])
        if body["principal"]!=self.principal:
            return {"state":"unavailable"}
        meta=body["metadata"]; end=meta["effective_end"]
        # Do not return an assertion when trusted live scope/evidence no longer
        # admits it. The historical receipt and revision remain immutable.
        try:
            live=(self.observe_accepted(body["basis"]) if self.observe_accepted
                  else self.observe(product,case_id))
            _observation(live)
        except InvalidApproval:
            return {"state":"needs_review"}
        prior=body["basis"]
        if any(live[k]!=prior[k] for k in
               ("product","case_id","draft","incarnation","evidence_generation","pins","draft_case")):
            return {"state":"needs_review"}
        if at<_utc(meta["effective_from"]) or (end["state"]=="at" and at>=_utc(end["at"])):
            return {"state":"not_applicable"}
        if end["state"]=="unknown":
            return {"state":"unknown_applicability"}
        return {"state":"accepted","receipt":row[0],"version":row[1],"recorded_at":row[2],"selection":body}
