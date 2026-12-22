"""Product-wide owner statement journal behind authenticated desktop owner.

Only trusted serialized workspace-owner code may instantiate this adapter.
Never use it from the renderer, a host grant, a case approval, or a restored
historical journal. Each category has at most one current statement in v1.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

if __package__:
    from .approval_owner import ApprovalOwner
    from .evidence_api import _existing_product, _private_file
    from .draft_store import _readonly
    from .evidence_store import EvidenceReader
    from .local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc
    from .product_statement_preflight import _candidate
else:
    from approval_owner import ApprovalOwner
    from evidence_api import _existing_product, _private_file
    from draft_store import _readonly
    from evidence_store import EvidenceReader
    from local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc
    from product_statement_preflight import _candidate

OPERATIONS={"read_product_statements","list_product_statement_sources","prepare_product_statement",
            "confirm_product_statement","decline_product_statement","read_product_statement_history"}
FILE="product-statements-v1.sqlite3"
POLICY="owner-product-statement-v1"
_SCHEMA=(
    """CREATE TABLE events (
        product TEXT NOT NULL, category TEXT NOT NULL, sequence INTEGER NOT NULL,
        receipt TEXT NOT NULL UNIQUE, attempt TEXT NOT NULL UNIQUE, review_digest TEXT NOT NULL UNIQUE,
        recorded TEXT NOT NULL, record_digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(product,category,sequence)
    ) WITHOUT ROWID""",
    """CREATE TRIGGER no_update_events BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'Immutable statements'); END""",
    """CREATE TRIGGER no_delete_events BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'Immutable statements'); END""",
)
_UNAVAILABLE={"state":"unavailable"}
_MAX_EVENTS=1000
_MAX_BYTES=65536


def _clock_text(value):
    _require(isinstance(value,datetime) and value.tzinfo is not None,"Owner UTC clock unavailable.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _schema(db):
    return tuple(x[0] for x in db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY rowid"))


def _validate_schema(db):
    _require(db.execute("PRAGMA user_version").fetchone()==(1,) and _schema(db)==_SCHEMA,
             "Unsupported statement journal schema.")


def _descriptor_owner(owner):
    _require(type(owner) is ApprovalOwner and re.fullmatch(r"/proc/self/fd/[0-9]+",str(owner.root)),
             "A descriptor-backed workspace owner is required.")
    info=owner.root.stat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700
             and owner.workspace_binding==sha256(f"{info.st_dev:x}:{info.st_ino:x}".encode("ascii")).hexdigest()[:32],
             "Workspace identity changed.")
    return owner


class ProductStatementOwner:
    def __init__(self, owner):
        self.owner=_descriptor_owner(owner)
        self.pending={}
        self.path=owner.root/FILE

    def _now(self):
        return self.owner.clock() if self.owner.clock else datetime.now(timezone.utc)

    def _scope(self,product,category):
        _descriptor_owner(self.owner)
        _hex(product)
        _require(category in ("purpose","goal"),"Choose purpose or goal.")
        _require(_existing_product(_private_file(self.owner.root,"drafts-v1.sqlite3"))==product,
                 "Product identity changed.")

    def _private(self):
        info=self.path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                 and stat.S_IMODE(info.st_mode)==0o600,"Untrusted product statement journal.")

    @contextmanager
    def _open(self,write=False):
        if write and not os.path.lexists(self.path):
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
            os.close(fd)
        self._private()
        with closing(self.owner._open(self.path,read_only=not write)) as db:
            if write:
                db.execute("BEGIN IMMEDIATE")
                try:
                    if db.execute("PRAGMA user_version").fetchone()==(0,) and not _schema(db):
                        for sql in _SCHEMA:db.execute(sql)
                        db.execute("PRAGMA user_version=1")
                    _validate_schema(db)
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
            else:
                # A killed first confirmation may leave an exactly empty v0
                # file after SQLite rollback. It has no authority; permit an
                # explicit fresh review to initialize it later.
                if db.execute("PRAGMA user_version").fetchone()==(0,) and not _schema(db):
                    yield None
                else:
                    _validate_schema(db)
                    yield db

    def _records(self,db,product,category):
        rows=db.execute("""SELECT sequence,receipt,attempt,review_digest,recorded,record_digest,body FROM events
           WHERE product=? AND category=? ORDER BY sequence LIMIT ?""",(product,category,_MAX_EVENTS+1)).fetchall()
        _require(len(rows)<=_MAX_EVENTS,"Statement history limit exceeded.")
        result=[]
        previous=None
        for sequence,receipt,attempt,review_digest,recorded,record_digest,body in rows:
            _require(type(body) is str and len(body.encode())<=_MAX_BYTES,"Invalid statement record.")
            record=json.loads(body)
            _exact(record,("decision","receipt","attempt","review_digest","recorded_at"))
            decision=record["decision"]
            _exact(decision,("policy","principal","workspace","session","product","category","operation","previous",
                              "reason","effective_from","reviewed_at","nonce","citation"))
            _require(decision["policy"]==POLICY and decision["principal"]=="local-workspace-owner"
                     and decision["workspace"]==self.owner.workspace_binding
                     and decision["product"]==product and decision["category"]==category
                     and decision["previous"]==(previous["receipt"] if previous else None)
                     and decision["operation"] in ("approve","supersede","revoke")
                     and ((decision["operation"]=="approve" and previous is None) or
                          (decision["operation"] in ("supersede","revoke") and previous is not None))
                     and sequence==len(result)+1 and record["receipt"]==receipt and record["attempt"]==attempt
                     and record["recorded_at"]==recorded and record["review_digest"]==review_digest
                     and _digest(decision)==review_digest and _digest(record)==record_digest,
                     "Statement history scope or integrity mismatch.")
            _hex(receipt);_hex(attempt);_hex(decision["session"]);_hex(decision["nonce"])
            _text(decision["reason"],512)
            _require(_utc(decision["effective_from"])<=_utc(decision["reviewed_at"])<=_utc(recorded),
                     "Invalid statement clocks.")
            if previous:
                _require(_utc(recorded)>=_utc(previous["recorded_at"]) and
                         _utc(decision["effective_from"])>=_utc(previous["decision"]["effective_from"]),
                         "Statement history moves backward.")
            if decision["operation"]=="revoke":
                _require(decision["citation"] is None and previous["decision"]["operation"]!="revoke","Invalid revocation.")
            else:
                citation=decision["citation"]
                _exact(citation,("source_id","reference","start_line","end_line","caption","digest","revision_digest","quote"))
                _hex(citation["source_id"]);_hex(citation["digest"],64);_hex(citation["revision_digest"],64)
                _require(isinstance(citation["reference"],str) and re.fullmatch(r"[a-f0-9]{32}#text",citation["reference"])
                         and type(citation["start_line"]) is int and type(citation["end_line"]) is int
                         and 1<=citation["start_line"]<=citation["end_line"]<=20000 and isinstance(citation["quote"],str)
                         and 0<len(citation["quote"].encode())<=4096 and citation["quote"].strip()
                         and sha256(citation["quote"].encode()).hexdigest()==citation["digest"],"Invalid exact citation.")
            previous=record
            result.append(record)
        return result

    def _history(self,product,category):
        if not os.path.lexists(self.path):return []
        with self._open() as db:return [] if db is None else self._records(db,product,category)

    def _observe(self,decision):
        self._scope(decision["product"],decision["category"])
        if decision["operation"]=="revoke":return None
        citation=decision["citation"]
        exact=_candidate(self.owner.root,decision["product"],
                         {k:citation[k] for k in ("reference","source_id","start_line","end_line")})
        _require(exact==citation,"Statement source changed.")
        return exact

    def prepare(self,request):
        try:
            _exact(request,("product","category","operation","previous","reason","effective_from","locator"))
            product,category=request["product"],request["category"]
            self._scope(product,category)
            operation=request["operation"]
            _require(operation in ("approve","supersede","revoke"),"Choose explicit approval, supersession, or revocation.")
            _text(request["reason"],512)
            now=_clock_text(self._now())
            _require(_utc(request["effective_from"])<=_utc(now),"Future scheduled statements are unavailable.")
            history=self._history(product,category)
            prior=history[-1] if history else None
            _require(len(history)<_MAX_EVENTS and request["previous"]==(prior["receipt"] if prior else None),
                     "Current statement changed.")
            _require((operation=="approve" and prior is None) or
                     (operation=="supersede" and prior is not None) or
                     (operation=="revoke" and prior is not None and prior["decision"]["operation"]!="revoke"),
                     "Choose the exact operation for the current head.")
            if prior:
                _require(_utc(request["effective_from"])>=_utc(prior["decision"]["effective_from"])
                         and _utc(now)>=_utc(prior["recorded_at"]),"Statement time precedes prior head.")
            if operation=="revoke":
                _require(request["locator"] is None,"Revocation cannot approve another source.")
                citation=None
            else:
                citation=_candidate(self.owner.root,product,request["locator"])
            decision={k:request[k] for k in ("product","category","operation","previous","reason","effective_from")}
            decision.update(policy=POLICY,principal="local-workspace-owner",workspace=self.owner.workspace_binding,
                            session=self.owner.session,reviewed_at=now,nonce=secrets.token_hex(16),citation=citation)
            self._observe(decision)
            _require(self._history(product,category)==history,"Statement history changed.")
            token=_digest(decision)
            self.pending={k:v for k,v in self.pending.items() if _utc(v["reviewed_at"])+timedelta(minutes=5)>=_utc(now)}
            _require(len(self.pending)<16,"Too many outstanding statement reviews.")
            self.pending[token]=decision
            # Return a copy; callers must not be able to mutate trusted pending state.
            return {"state":"review_required","review_digest":token,"decision":json.loads(_json({k:decision[k] for k in ("product","category","operation","previous","reason","effective_from","citation")})),
                    "measured_outcome":"not_checked"}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def confirm(self,request):
        try:
            _exact(request,("product","category","review_digest","attempt","choice"))
            product,category=request["product"],request["category"]
            self._scope(product,category)
            token=_hex(request["review_digest"],64);attempt=_hex(request["attempt"])
            _require(request["choice"]=="confirm_reviewed_product_statement","Explicit owner confirmation required.")
            pending=self.pending.get(token)
            # Recover a previously committed receipt only, not current authority.
            history=self._history(product,category)
            recorded=next((x for x in history if x["attempt"]==attempt),None)
            if recorded:
                _require(recorded["review_digest"]==token,"Attempt belongs to another review.")
                return {"state":"recorded","receipt":recorded["receipt"],"recorded_at":recorded["recorded_at"]}
            _require(pending is not None and pending["product"]==product and pending["category"]==category
                     and pending["session"]==self.owner.session and pending["workspace"]==self.owner.workspace_binding,
                     "No matching current owner review.")
            now=_clock_text(self._now())
            _require(_utc(pending["reviewed_at"])<=_utc(now)<=_utc(pending["reviewed_at"])+timedelta(minutes=5),
                     "Review expired.")
            self._observe(pending)
            with self._open(write=True) as db:
                rows=self._records(db,product,category)
                head=rows[-1] if rows else None
                _require(len(rows)<_MAX_EVENTS and pending["previous"]==(head["receipt"] if head else None)
                         and (head is None or _utc(now)>=_utc(head["recorded_at"])),"Reviewed statement head changed.")
                self._observe(pending)
                receipt=secrets.token_hex(16)
                record={"decision":pending,"receipt":receipt,"attempt":attempt,"review_digest":token,"recorded_at":now}
                db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)",
                           (product,category,len(rows)+1,receipt,attempt,token,now,_digest(record),_json(record)))
                self._observe(pending)
                self._records(db,product,category)
            self.pending.pop(token,None)
            return {"state":"recorded","receipt":receipt,"recorded_at":now}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def read_current(self,product,category):
        try:
            self._scope(product,category)
            records=self._history(product,category)
            if not records:return {"state":"unknown"}
            head=records[-1]
            if head["decision"]["operation"]=="revoke":return {"state":"revoked","receipt":head["receipt"]}
            _require(_utc(head["recorded_at"])<=_utc(_clock_text(self._now())),"Owner clock precedes head.")
            try:
                self._observe(head["decision"])
            except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
                return {"state":"needs_review","receipt":head["receipt"]}
            _require(self._history(product,category)==records,"Statement history changed.")
            self._observe(head["decision"])
            return {"state":"approved_statement","receipt":head["receipt"],"category":category,
                    "citation":head["decision"]["citation"],"effective_from":head["decision"]["effective_from"],
                    "recorded_at":head["recorded_at"],"reason":head["decision"]["reason"],"measured_outcome":"not_checked"}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def read_history(self,product,category):
        try:
            self._scope(product,category)
            # Metadata only; exact old bytes remain in ordinary Evidence.
            return {"state":"statement_history","records":[{"receipt":r["receipt"],"recorded_at":r["recorded_at"],
                    "effective_from":r["decision"]["effective_from"],"operation":r["decision"]["operation"],
                    "reason":r["decision"]["reason"],"citation":({k:v for k,v in r["decision"]["citation"].items() if k!="quote"}
                      if r["decision"]["citation"] else None)} for r in self._history(product,category)]}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def read_history_view(self, request):
        """Owner-only recent journal history or one exact, never-current source."""
        try:
            _exact(request,("product","category","receipt"))
            product,category,receipt=(request[k] for k in ("product","category","receipt"))
            self._scope(product,category)
            if receipt is not None:_hex(receipt)
            records=self._history(product,category)
            _require(not records or _utc(records[-1]["recorded_at"])<=_utc(_clock_text(self._now())),
                     "Owner clock precedes history.")
            def project(row):
                decision=row["decision"]
                return {"receipt":row["receipt"],"previous":decision["previous"],"operation":decision["operation"],
                        "reason":decision["reason"],"effective_from":decision["effective_from"],
                        "recorded_at":row["recorded_at"],"has_source":decision["citation"] is not None}
            selected=next((row for row in records[-20:] if row["receipt"]==receipt),None) if receipt is not None else None
            context={"product":product,"category":category}
            if receipt is None:
                reply={"state":"product_statement_history",**context,"rows":[project(row) for row in reversed(records[-20:])],
                       "partial":len(records)>20}
            elif selected and selected["decision"]["citation"]:
                recorded=selected["decision"]["citation"]
                locator={key:recorded[key] for key in ("reference","source_id","start_line","end_line")}
                checked,corrected=_candidate(self.owner.root,product,locator,archived=True)
                _require(checked==recorded,"Original statement source changed.")
                reply={"state":"product_statement_history_source",**context,"row":project(selected),
                       "citation":checked,"source_state":"linked_correction" if corrected else "original_retained"}
            else:return _UNAVAILABLE
            self._scope(product,category)
            _require(self._history(product,category)==records,"Statement history changed.")
            if selected:
                _require(_candidate(self.owner.root,product,locator,archived=True)==(checked,corrected),
                         "Original statement source changed during review.")
            return reply
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def decline(self,request):
        try:
            _exact(request,("product","category","review_digest"))
            self._scope(request["product"],request["category"])
            token=_hex(request["review_digest"],64)
            pending=self.pending.get(token)
            _require(pending is not None and pending["product"]==request["product"]
                     and pending["category"]==request["category"],"Unknown statement review.")
            self.pending.pop(token)
            return {"state":"declined"}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def list_sources(self,product):
        try:
            self._scope(product,"purpose")
            path=_private_file(self.owner.root,"evidence-v1.sqlite3")
            result=[];partial=False
            if path.exists():
                with closing(_readonly(path)) as db:
                    reader=EvidenceReader(db)
                    if reader._has_table("evidence_revisions"):
                        rows=db.execute("SELECT revision FROM evidence_revisions WHERE product=? ORDER BY rowid DESC LIMIT 21",(product,)).fetchall()
                        partial=len(rows)>20
                        for (revision,) in rows[:20]:
                            try:
                                ref=revision+"#text"
                                if reader._has_table("explicit_evidence_revisions") and db.execute(
                                    "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",(product,ref)).fetchone():
                                    partial=True
                                    continue
                                exact=reader.passage(product,ref)
                                if not exact["lines"]:
                                    partial=True
                                    continue
                                result.append({k:exact[k] for k in ("reference","source_id","caption","lines")})
                            except (ValueError,TypeError,LookupError):
                                partial=True
            self._scope(product,"purpose")
            return {"state":"statement_sources","product":product,"rows":result,"partial":partial}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            return _UNAVAILABLE

    def __call__(self,name,value):
        try:
            if name=="prepare_product_statement":return self.prepare(value)
            if name=="confirm_product_statement":return self.confirm(value)
            if name=="decline_product_statement":return self.decline(value)
            if name=="read_product_statement_history":return self.read_history_view(value)
            _exact(value,("product",))
            product=value["product"]
            self._scope(product,"purpose")
            if name=="list_product_statement_sources":return self.list_sources(product)
            if name=="read_product_statements":
                result={k:self.read_current(product,k) for k in ("purpose","goal")}
                if any(v["state"]=="unavailable" for v in result.values()) or result!={k:self.read_current(product,k) for k in ("purpose","goal")}:return _UNAVAILABLE
                return {"state":"product_statements","product":product,**result}
        except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,LookupError):
            pass
        return _UNAVAILABLE
