"""Owner-only adapter from committed local drafts and selected original bytes.

Use only inside the serialized desktop-owner dispatcher. The renderer carries
locators and an opaque selection hash, not evidence bytes, principal or grant.
A read/prepare with no journal does not create one.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat

if __package__:
    from .draft_store import _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MAX_SOURCE, MissingRevision
    from .local_approval_store import InvalidApproval, LocalApprovalStore, StaleApproval, _digest, _exact, _hex, _metadata, _observation, _require, _utc
else:
    from draft_store import _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MAX_SOURCE, MissingRevision
    from local_approval_store import InvalidApproval, LocalApprovalStore, StaleApproval, _digest, _exact, _hex, _metadata, _observation, _require, _utc

_OPERATIONS = {"prepare_baseline","approve_baseline","read_baseline","recover_baseline_receipt","read_baseline_history","read_historical_decision"}
_FILE = "local-approvals-v1.sqlite3"


class ApprovalOwner:
    def __init__(self, root, *, workspace_identity, session, clock=None):
        self.root=Path(root)
        self.workspace_binding=sha256(workspace_identity.encode("ascii")).hexdigest()[:32]
        self.session=_hex(session)
        self.clock=clock

    def _basis(self, product, case_id, locators, *, pinned=None, correction_ref=None):
        with closing(_readonly(_private_file(self.root,"drafts-v1.sqlite3"))) as db:
            _require(db.execute("PRAGMA user_version").fetchone()==(1,),"No local draft schema.")
            row=db.execute("""SELECT r.draft,r.revision,r.receipt,r.body FROM draft_workspace w
                     JOIN draft_heads h ON (h.product,h.draft)=(w.product,w.draft)
                     JOIN draft_revisions r ON (r.product,r.draft)=(h.product,h.draft)
                     WHERE w.slot=1 AND w.product=? AND r.revision=COALESCE(?,h.revision)
                     AND length(CAST(r.body AS BLOB))<=262144""",
                     (product,pinned["draft_revision"] if pinned else None)).fetchone()
        _require(row is not None,"No permitted saved draft in this product.")
        draft,revision,receipt,body=row
        rows=[case for case in json.loads(body)["cases"] if case["id"]==case_id]
        _require(len(rows)==1,"Missing exact case.")
        case={k:rows[0][k] for k in ("name","condition","outcome")}
        _require(type(locators) is list and 1<=len(locators)<=16,"Choose exact evidence passages.")
        pins=[]
        with closing(_readonly(_private_file(self.root,"evidence-v1.sqlite3"))) as db:
            reader=EvidenceReader(db)
            for locator in locators:
                _exact(locator, ("reference","start_line","end_line"))
                ref,start,end=(locator[k] for k in ("reference","start_line","end_line"))
                size=reader.byte_length(product,ref)
                _require(type(size) is int and 0<=size<=MAX_SOURCE,"Evidence byte budget exceeded.")
                exact=reader.passage(product,ref,start,end)
                has_replacement=reader._has_table("explicit_evidence_revisions") and db.execute(
                    "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                    (product,ref)).fetchone()
                _require(not has_replacement or ref == correction_ref,"The evidence has an explicitly linked correction.")
                pins.append({**locator,"source_id":exact["source_id"],"source_head":ref,
                             "digest":sha256(exact["raw"]).hexdigest()})
        return {"product":product,"draft":draft,"case_id":case_id,"draft_revision":revision,"draft_receipt":receipt,
                "draft_digest":sha256(body.encode("utf-8")).hexdigest(),"incarnation":self.workspace_binding,
                "evidence_generation":_digest(pins),"pins":pins,"draft_case":case}

    def _active_basis(self, pinned):
        locators=[{key:pin[key] for key in ("reference","start_line","end_line")} for pin in pinned["pins"]]
        live=self._basis(pinned["product"],pinned["case_id"],locators,pinned=pinned)
        _require(live["draft_digest"]==pinned["draft_digest"] and live["draft_receipt"]==pinned["draft_receipt"],
                 "The recorded draft basis cannot be verified.")
        return live

    def _open(self,path,*,read_only=False):
        info=path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                 and stat.S_IMODE(info.st_mode)==0o600,"Untrusted approval journal.")
        if read_only:
            return _readonly(path)
        db=sqlite3.connect(path.absolute().as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            return db
        except BaseException:
            db.close()
            raise

    def _history(self,path,product,case_id,cutoffs=None):
        if _existing_product(_private_file(self.root,"drafts-v1.sqlite3"))!=product or not path.exists():
            return {"state":"unavailable"}
        info=path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                 and stat.S_IMODE(info.st_mode)==0o600,"Untrusted approval journal.")
        with closing(_readonly(path)) as db:
            _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported approval store.")
            if cutoffs is None:
                rows=db.execute("""SELECT version,receipt,recorded,body,selection FROM approvals
                  WHERE product=? AND case_id=? ORDER BY version DESC LIMIT 21""",(product,case_id)).fetchall()
            else:
                recorded_at,effective_at=cutoffs
                rows=db.execute("""SELECT version,receipt,recorded,body,selection FROM approvals
                  WHERE product=? AND case_id=? AND recorded<=? AND starts<=?
                  ORDER BY version DESC LIMIT 1""",(product,case_id,
                    recorded_at.isoformat(timespec="microseconds").replace("+00:00","Z"),
                    effective_at.isoformat(timespec="microseconds"))).fetchall()
        if not rows:
            return {"state":"unavailable"}
        history=[]
        for version,receipt,recorded,value,selection in rows[:20]:
            stored=json.loads(value)
            basis,meta=stored["basis"],stored["metadata"]
            _observation(basis)
            _metadata(meta)
            if (stored["principal"]!="local-workspace-owner" or stored["choice"]!="approve_selected"
                    or basis["incarnation"]!=self.workspace_binding or _digest(stored)!=selection
                    or (basis["product"],basis["case_id"])!=(product,case_id)):
                return {"state":"unavailable"}
            # Historical decisions retain their original recorded/effective clocks.
            # Returning metadata is not proof of today's applicability or authority.
            history.append({"version":version,"receipt":receipt,"recorded_at":recorded,
                "draft_revision":basis["draft_revision"],"effective_from":meta["effective_from"],
                "effective_end":meta["effective_end"]})
        result={"state":"approval_history","product":product,"case_id":case_id,
                "versions":history,"more":len(rows)>20}
        if cutoffs is not None:
            end=history[0]["effective_end"]
            result["historical_applicability"]=("unknown" if end["state"]=="unknown" else
                "not_applicable" if end["state"]=="at" and _utc(end["at"])<=cutoffs[1] else "recorded_interval")
            result["cutoffs"]={"recorded_at":cutoffs[0].isoformat(timespec="microseconds").replace("+00:00","Z"),
                "effective_at":cutoffs[1].isoformat(timespec="microseconds").replace("+00:00","Z")}
        return result

    def _historical_decision(self,path,product,case_id,receipt):
        unavailable={"state":"unavailable"}
        if _existing_product(_private_file(self.root,"drafts-v1.sqlite3"))!=product or not path.exists():
            return unavailable
        with closing(self._open(path,read_only=True)) as db:
            _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported approval store.")
            row=db.execute("""SELECT version,body,selection FROM approvals
                WHERE product=? AND case_id=? AND receipt=? AND length(CAST(body AS BLOB))<=400000""",
                (product,case_id,receipt)).fetchone()
        if row is None:
            return unavailable
        version,body,selection=row
        stored=json.loads(body)
        basis,meta=stored["basis"],stored["metadata"]
        _observation(basis)
        _metadata(meta)
        if (stored["principal"]!="local-workspace-owner" or stored["choice"]!="approve_selected" or
                basis["incarnation"]!=self.workspace_binding or
                (basis["product"],basis["case_id"])!=(product,case_id) or _digest(stored)!=selection or
                type(version) is not int or not 0<version<2**53):
            return unavailable
        # A record of a past choice, not authorization or current proof. No
        # draft or source bytes escape. Only the owner-approved exact citation
        # locators and passage digests allow later read-only inspection.
        return {"state":"historical_decision","product":product,"case_id":case_id,"receipt":receipt,"version":version,
                "conditions":meta["conditions"],"outcome":meta["outcome"],"protections":meta["protections"],
                "exclusions":meta["exclusions"],"questions":meta["questions"],
                "citations":[{k:pin[k] for k in ("reference","source_id","start_line","end_line","digest")}
                             for pin in basis["pins"]]}

    def _linked_corrections_now(self,path,product,case_id,receipt):
        """Current explicit source links for one independently recorded receipt.

        The history row stays immutable. These links have no historical clock
        and must never be interpreted as applicability, materiality or a new
        owner decision. No schema or journal is created by this read.
        """
        unavailable={"state":"unavailable"}
        selected=self._historical_decision(path,product,case_id,receipt)
        if selected.get("state")!="historical_decision":
            return unavailable

        def snapshot():
            rows=[]; fingerprints=[]; displayed=0
            with closing(_readonly(_private_file(self.root,"evidence-v1.sqlite3"))) as db:
                reader=EvidenceReader(db)
                _require(reader._has_table("explicit_evidence_revisions"),"Explicit revision lineage is unavailable.")
                def successors(ref):
                    return db.execute("""SELECT revision FROM explicit_evidence_revisions
                        WHERE product=? AND prior=? LIMIT 2""",(product,ref)).fetchall()
                def exact(ref,start=None,end=None,*,limit=MAX_SOURCE):
                    size=reader.byte_length(product,ref)
                    _require(type(size) is int and 0<=size<=limit,"Linked source is not bounded.")
                    value=reader.passage(product,ref,start,end)
                    caption=value["caption"]
                    _require(isinstance(caption,str) and 0<len(caption.encode("utf-8"))<=512,
                             "Exact source caption is unavailable.")
                    return value
                def fingerprint(value):
                    return (value["reference"],value["source_id"],value["content_sha"],value["caption"],
                            sha256(value["raw"]).hexdigest())
                for pin in selected["citations"]:
                    ref,start,end=(pin[k] for k in ("reference","start_line","end_line"))
                    original=exact(ref,start,end)
                    _require(original["source_id"]==pin["source_id"] and
                             sha256(original["raw"]).hexdigest()==pin["digest"],"Original recorded citation changed.")
                    links=successors(ref); trail=[fingerprint(original)]
                    if links:
                        _require(len(rows)<4 and reader.byte_length(product,ref)<=4096,
                                 "Too much linked correction context for this view.")
                        seen={ref}; previous=ref
                        for count in range(1,9):
                            _require(len(links)==1,"Linked revision branches or is unavailable.")
                            successor=_hex(links[0][0])+"#text"
                            _require(successor not in seen and reader.prior_of(product,successor)==previous,
                                     "Linked revision is not an exact successor.")
                            newest=exact(successor,limit=4096)
                            _require(newest["source_id"]==pin["source_id"],"Linked revision crossed source identity.")
                            seen.add(successor); trail.append(fingerprint(newest))
                            links=successors(successor)
                            if not links:break
                            previous=successor
                        else:
                            raise InvalidApproval("Linked correction context exceeds its chain limit.")
                        displayed+=len(original["raw"])+len(newest["raw"])
                        _require(displayed<=32768,"Linked correction text exceeds its display limit.")
                        rows.append({"original":{**pin,"caption":original["caption"],"text":original["raw"].decode("utf-8")},
                                     "replacement":{"reference":newest["reference"],"source_id":newest["source_id"],
                                         "start_line":None,"end_line":None,"digest":sha256(newest["raw"]).hexdigest(),
                                         "caption":newest["caption"],"text":newest["raw"].decode("utf-8")},
                                     "links":count})
                    fingerprints.append(tuple(trail))
            return rows,fingerprints

        first=snapshot()
        # Fresh coherent read after resolving every exact source. The serialized
        # ordinary owner cannot write concurrently, but changed/corrupt external
        # storage must not silently select a different source or old context.
        if (self._historical_decision(path,product,case_id,receipt)!=selected or snapshot()!=first or
                self._historical_decision(path,product,case_id,receipt)!=selected):
            return unavailable
        return {"state":"historical_corrections_now","product":product,"case_id":case_id,
                "receipt":receipt,"version":selected["version"],"corrections":first[0]}

    def correction_context(self, product, case_id, draft, utc, *, include_review_time=False):
        """Owner-local context for one exact correction; never a current approval."""
        try:
            cutoff = utc.removesuffix("Z") + "+00:00"
            with closing(self._open(_private_file(self.root, _FILE), read_only=True)) as db:
                _require(db.execute("PRAGMA user_version").fetchone() == (1,), "Unsupported approval store.")
                row = db.execute("""SELECT receipt,body,selection,recorded FROM approvals
                    WHERE product=? AND case_id=? AND recorded<=? AND starts<=?
                    ORDER BY version DESC LIMIT 1""",
                    (product,case_id,utc,cutoff)).fetchone()
            receipt,body,digest,recorded = row
            if not isinstance(body,str) or len(body.encode()) > 400000:
                return None
            stored = json.loads(body)
            basis = stored["basis"]
            _observation(basis)
            _metadata(stored["metadata"])
            end = stored["metadata"]["effective_end"]
            if end["state"] == "unknown" or (end["state"] == "at" and _utc(end["at"]) <= _utc(utc)):
                return None
            if (stored["principal"], stored["choice"], basis["incarnation"],
                    basis["product"], basis["case_id"], basis["draft"], _digest(stored)) != (
                    "local-workspace-owner", "approve_selected", self.workspace_binding, product, case_id, draft, digest):
                return None
            with closing(_readonly(_private_file(self.root, "evidence-v1.sqlite3"))) as db:
                reader = EvidenceReader(db)
                if not reader._has_table("explicit_evidence_revisions"):
                    return None
                def successors(ref):
                    return db.execute("""SELECT revision FROM explicit_evidence_revisions
                        WHERE product=? AND prior=? LIMIT 2""", (product,ref)).fetchall()
                result = None
                for pin in basis["pins"]:
                    ref,start,end = (pin[k] for k in ("reference","start_line","end_line"))
                    linked = successors(ref)
                    if not linked:
                        continue
                    if result is not None or len(linked) != 1:
                        return None
                    # Resolve only a bounded, unbranched explicit chain. A later
                    # exact revision is not an inference of materiality.
                    size = reader.byte_length(product,ref)
                    if type(size) is not int or not 0 < size <= 4096:
                        return None
                    old = reader.passage(product,ref,start,end)
                    seen = {ref}
                    prior = ref
                    for _ in range(8):
                        if len(linked) != 1:
                            return None
                        successor = linked[0][0] + "#text"
                        if successor in seen or reader.prior_of(product, successor) != prior:
                            return None
                        size = reader.byte_length(product, successor)
                        if type(size) is not int or not 0 < size <= 4096:
                            return None
                        new = reader.passage(product,successor)
                        if new["source_id"] != old["source_id"]:
                            return None
                        seen.add(successor)
                        linked = successors(successor)
                        if not linked:
                            break
                        prior = successor
                    else:
                        return None
                    if (old["source_id"] != pin["source_id"] or new["source_id"] != old["source_id"]
                            or sha256(old["raw"]).hexdigest() != pin["digest"]):
                        return None
                    result = {"previous_receipt":receipt,
                        "original":{"reference":ref,"start_line":start,"end_line":end,"text":old["raw"].decode("utf-8")},
                        "replacement":{"reference":successor,"text":new["raw"].decode("utf-8")}}
                if result is None:
                    return None
                locators = [{key:pin[key] for key in ("reference","start_line","end_line")}
                            for pin in basis["pins"]]
                live = self._basis(product,case_id,locators,pinned=basis,
                                   correction_ref=result["original"]["reference"])
                if live != basis:
                    return None
                if include_review_time:
                    _utc(recorded)
                    result["previous_review_recorded_at"]=recorded
                return result
        except (InvalidApproval, DamagedRevision, InvalidLocator, MissingRevision,
                sqlite3.Error, OSError, KeyError, TypeError, ValueError):
            return None

    def __call__(self, operation, data):
        if operation not in _OPERATIONS:
            return {"state":"invalid"}
        try:
            fields={"product","case_id"}
            if operation in ("prepare_baseline","approve_baseline"):
                fields|={"metadata","locators","draft","draft_revision","draft_receipt"}
            if operation=="approve_baseline":
                fields|={"choice","attempt","review_digest"}
            elif operation=="recover_baseline_receipt":
                fields.add("attempt")
            elif operation=="read_baseline" or (operation=="read_baseline_history" and
                    isinstance(data,dict) and ("recorded_at" in data or "effective_at" in data)):
                fields|={"recorded_at","effective_at"}
            elif operation=="read_historical_decision":
                fields.add("receipt")
                if isinstance(data,dict) and "context" in data:
                    fields.add("context")
                    _require(data["context"]=="linked_corrections_now","Unknown historical context.")
            _exact(data,fields)
            product,case_id=_hex(data["product"]),_hex(data["case_id"])
            path=_private_file(self.root,_FILE)
            if operation=="read_baseline_history":
                return self._history(path,product,case_id,(_utc(data["recorded_at"]),_utc(data["effective_at"]))
                    if "recorded_at" in data else None)
            if operation=="read_historical_decision":
                receipt=_hex(data["receipt"])
                if "context" in data:
                    return self._linked_corrections_now(path,product,case_id,receipt)
                return self._historical_decision(path,product,case_id,receipt)
            binding=None
            if operation in ("prepare_baseline","approve_baseline"):
                revision=data["draft_revision"]
                _require(type(revision) is int and 0<revision<2**63,"Missing saved draft revision.")
                shown=(_hex(data["draft"]),revision,_hex(data["draft_receipt"]))
                binding=_digest({"draft":shown,"locators":data["locators"]})

            def observe(p,c):
                current=self._basis(p,c,data["locators"])
                _require(tuple(current[k] for k in ("draft","draft_revision","draft_receipt"))==shown,
                         "The visible saved draft has changed.")
                _require(current["draft_case"]["outcome"]==data["metadata"]["outcome"],
                         "The reviewed outcome differs from the saved case.")
                return current

            read_only=operation in ("read_baseline","recover_baseline_receipt")

            def journal(db):
                return LocalApprovalStore(db,principal="local-workspace-owner",observe=observe,
                    review_session=self.session,observe_accepted=self._active_basis,clock=self.clock,request_binding=binding,read_only=read_only)

            if not path.exists():
                if operation in ("read_baseline","recover_baseline_receipt"):
                    return {"state":"unavailable"}
                with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
                    prepared=journal(db).prepare(product,case_id,data["metadata"])
                if operation=="prepare_baseline":
                    return prepared
                _require(data["choice"]=="approve_selected","No implicit approval.")
                _hex(data["attempt"]); _hex(data["review_digest"],64)
                if prepared["review_digest"]!=data["review_digest"]:
                    raise StaleApproval("Review the exact current selection.")
                # Create only after matching an explicit action and a live
                # selection; the single workspace owner serializes operations.
                with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):
                    pass

            with closing(self._open(path,read_only=read_only)) as db:
                store=journal(db)
                if operation=="approve_baseline":
                    return store.approve(product,case_id,choice=data["choice"],attempt=data["attempt"],
                        review_digest=data["review_digest"],metadata=data["metadata"])
                if operation=="prepare_baseline":
                    return store.prepare(product,case_id,data["metadata"])
                if operation=="recover_baseline_receipt":
                    return store.receipt(product,case_id,data["attempt"]) or {"state":"unavailable"}
                return store.read(product,case_id,data["recorded_at"],data["effective_at"])
        except StaleApproval:
            return {"state":"review_again"}
        except (InvalidApproval, DamagedRevision, InvalidLocator, MissingRevision, OSError,
                sqlite3.Error, KeyError, TypeError, ValueError):
            # Do not expose private paths, source byte contents or SQLite diagnostics.
            return {"state":"unavailable"}
