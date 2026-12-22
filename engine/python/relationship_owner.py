"""Explicit local-owner dependency admission between two accepted case revisions.

Caller must be the serialized authenticated desktop owner. No renderer grant
or operation wire-up belongs to this core. No relation is inferred from pins,
wording, shared terms, or from a previous approval alone.
"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import sqlite3
from uuid import uuid4

if __package__:
    from .approval_owner import ApprovalOwner
    from .feature_owner import FeatureOwner
    from .draft_store import _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MissingRevision, MAX_SOURCE
    from .local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc
else:
    from approval_owner import ApprovalOwner
    from feature_owner import FeatureOwner
    from draft_store import _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MissingRevision, MAX_SOURCE
    from local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc

_FILE="local-relationships-v1.sqlite3"
_POLICY="owner-dependency-v1"
_REQUEST={"product","source","target","kind","wording","citation","effective_from","effective_end"}
_UNAVAILABLE={"state":"unavailable"}
_UNKNOWN={"state":"unknown"}
OPERATIONS=frozenset({"list_relationship_context","prepare_relationship","approve_relationship","read_relationship","recover_relationship_receipt","prepare_relationship_view","read_relationship_page","read_relationship_citation"})
_GRAPH_LIMIT=128
_PAGE_LIMIT=4
_SCHEMA="""CREATE TABLE relationship_admissions (
    product TEXT NOT NULL, receipt TEXT NOT NULL, attempt TEXT NOT NULL,
    request_digest TEXT NOT NULL, review_digest TEXT NOT NULL,
    recorded_at TEXT NOT NULL, body TEXT NOT NULL, body_digest TEXT NOT NULL, edge_key TEXT NOT NULL,
    PRIMARY KEY(product,receipt), UNIQUE(product,attempt), UNIQUE(product,request_digest), UNIQUE(product,edge_key)
)"""


def _edge_key(request):
    # One immutable directed relationship per exact endpoint revision pair.
    # New wording for the same edge requires a future explicit supersession
    # workflow, never an ambiguous duplicate positive edge.
    return _digest({"source":request["source"],"target":request["target"],"kind":request["kind"]})


def _stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


class RelationshipOwner:
    def __init__(self, approval_owner):
        _require(isinstance(approval_owner,ApprovalOwner),"An authenticated local owner is required.")
        self.approval=approval_owner

    def _now(self):
        now=(self.approval.clock or (lambda:datetime.now(timezone.utc)))()
        _require(isinstance(now,datetime) and now.tzinfo is not None,"Trusted time required.")
        return _stamp(now)

    def _endpoint(self,product,endpoint,recorded,effective):
        _exact(endpoint,{"case_id","baseline_receipt"})
        case,receipt=_hex(endpoint["case_id"]),_hex(endpoint["baseline_receipt"])
        accepted=self.approval("read_baseline",{"product":product,"case_id":case,
                            "recorded_at":recorded,"effective_at":effective})
        _require(accepted.get("state")=="accepted" and accepted.get("receipt")==receipt,
                 "Endpoint approval is no longer applicable.")
        basis,meta=accepted["selection"]["basis"],accepted["selection"]["metadata"]
        _require(basis["product"]==product and basis["case_id"]==case and
                 basis["incarnation"]==self.approval.workspace_binding,"Endpoint scope differs.")
        return {"case_id":case,"baseline_receipt":receipt,"version":accepted["version"],
                "name":basis["draft_case"]["name"],"draft":basis["draft"],
                "draft_revision":basis["draft_revision"],"draft_receipt":basis["draft_receipt"],
                "conditions":meta["conditions"],"effective_from":meta["effective_from"],
                "effective_end":meta["effective_end"],"approval_digest":_digest(accepted["selection"])}

    def _proof(self,product,locator):
        _exact(locator,{"reference","start_line","end_line"})
        ref=locator["reference"]
        path=_private_file(self.approval.root,"evidence-v1.sqlite3")
        with closing(_readonly(path)) as db:
            reader=EvidenceReader(db)
            size=reader.byte_length(product,ref)
            _require(type(size) is int and 0<size<=MAX_SOURCE,"Evidence size is unavailable.")
            passage=reader.passage(product,ref,locator["start_line"],locator["end_line"])
            superseded=reader._has_table("explicit_evidence_revisions") and db.execute(
                "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                (product,ref)).fetchone()
            _require(not superseded and passage["reference"]==ref and bool(passage["raw"]),
                     "Exact current evidence is required.")
            return {**locator,"source_id":_hex(passage["source_id"]),
                    "digest":sha256(passage["raw"]).hexdigest()}

    def _request(self,data):
        _exact(data,_REQUEST)
        product=_hex(data["product"])
        _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,
                 "Outside current local product.")
        _require(data["kind"]=="DEPENDS_ON","Only explicitly reviewed directed dependency is supported.")
        _text(data["wording"])
        for key in ("source","target"):
            _exact(data[key],{"case_id","baseline_receipt"})
            _hex(data[key]["case_id"]); _hex(data[key]["baseline_receipt"])
        _require(data["source"]["case_id"]!=data["target"]["case_id"],"No self dependency.")
        start=_utc(data["effective_from"])
        end=data["effective_end"]
        _require(type(end) is dict and end.get("state") in ("open","at"),"Known effective end required.")
        _exact(end,{"state","at"} if end["state"]=="at" else {"state"})
        if end["state"]=="at":
            _require(_utc(end["at"])>start,"Nonempty effective interval required.")
        # Validate exact locator shape before reading product authority.
        _exact(data["citation"],{"reference","start_line","end_line"})
        _json(data)
        return product

    def _selection(self,data,recorded,effective):
        product=self._request(data)
        source=self._endpoint(product,data["source"],recorded,effective)
        target=self._endpoint(product,data["target"],recorded,effective)
        _require(source["conditions"]==target["conditions"],"Case applicability is not exactly equal.")
        start=_utc(data["effective_from"])
        end=data["effective_end"]
        for endpoint in (source,target):
            _require(start>=_utc(endpoint["effective_from"]),"Relationship predates endpoint eligibility.")
            endpoint_end=endpoint["effective_end"]
            _require(endpoint_end["state"]!="unknown","Endpoint applicability unknown.")
            if endpoint_end["state"]=="at":
                _require(end["state"]=="at" and _utc(end["at"])<=_utc(endpoint_end["at"]),
                         "Relationship exceeds endpoint eligibility.")
        return {"policy":_POLICY,"owner":self.approval.workspace_binding,"request":data,
                "source":source,"target":target,"applicability":_digest(source["conditions"]),
                "proof":self._proof(product,data["citation"])}

    def _prepare(self,data,now):
        # Only what applies now is eligible. A relation never establishes a
        # historical case retroactively: both receipts must also apply at start.
        _require(_utc(data["effective_from"])<=_utc(now) and
                 (data["effective_end"]["state"]=="open" or _utc(now)<_utc(data["effective_end"]["at"])),
                 "Review is only for currently applicable relationships.")
        selected=self._selection(data,now,now)
        _require(self._selection(data,now,data["effective_from"])==selected,
                 "The reviewed endpoints did not apply throughout the selected start.")
        digest=_digest({"selection":selected,"review_session":self.approval.session})
        return {"state":"review_required","review_digest":digest,"selection":selected}

    def _check_db(self,db):
        _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported relationship journal.")
        schema=db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='relationship_admissions'").fetchone()
        _require(schema==(_SCHEMA,),"Unexpected relationship journal schema.")
        _require(db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name").fetchall()==[("relationship_admissions",)],"Unknown relationship journal inventory.")

    def _read_row(self,row):
        if row is None:return None
        product,receipt,attempt,request_digest,review_digest,recorded,body,digest,edge_key=row
        selected=json.loads(body)
        _require(_digest(selected)==digest and _digest(selected["request"])==request_digest
                 and selected["policy"]==_POLICY and selected["owner"]==self.approval.workspace_binding
                 and selected["request"]["product"]==product and _edge_key(selected["request"])==edge_key,"Stored relationship cannot be verified.")
        _hex(receipt); _hex(attempt); _hex(review_digest,64); _utc(recorded)
        return {"state":"recorded","receipt":receipt,"recorded_at":recorded,"selection":selected}

    def _existing(self,db,product,attempt,digest,review):
        row=db.execute("SELECT * FROM relationship_admissions WHERE product=? AND attempt=?",
                       (product,attempt)).fetchone()
        if row is None:return None
        _require(row[3]==digest and row[4]==review,"Attempt belongs to another reviewed selection.")
        return self._read_row(row)

    @staticmethod
    def _node(endpoint):
        return {"id":_json([endpoint["case_id"],endpoint["baseline_receipt"]]),"label":endpoint["name"],"kind":"Accepted behavior"}

    def _root(self,product,root,now):
        _require(type(root) is str and len(root)<=180,"Invalid root.")
        endpoint=json.loads(root)
        _require(type(endpoint) is list and len(endpoint)==2 and _json(endpoint)==root,"Invalid root.")
        return self._endpoint(product,{"case_id":endpoint[0],"baseline_receipt":endpoint[1]},now,now)

    def _graph(self,product,root,path,now):
        anchor=self._root(product,root,now)
        root_node=self._node(anchor)
        paths=[]; nodes={root:root_node}; pins={}; version=[]; incomplete=False; withheld=0
        if path.exists():
            with closing(self.approval._open(path,read_only=True)) as db:
                self._check_db(db)
                rows=db.execute("SELECT * FROM relationship_admissions WHERE product=? ORDER BY recorded_at,receipt LIMIT ?",(product,_GRAPH_LIMIT+1)).fetchall()
            incomplete=len(rows)>_GRAPH_LIMIT
            for row in rows[:_GRAPH_LIMIT]:
                stored=self._read_row(row); selected=stored["selection"]; req=selected["request"]
                # Count only records whose stated endpoint is this exact root.
                related=[req[role] for role in ("source","target") if req[role]["case_id"]==anchor["case_id"]]
                if not related:continue
                version.append([stored["receipt"],row[7]])
                # Older receipts for this same product case are unknown for
                # the selected current revision, not evidence of no relation.
                if not any(item["baseline_receipt"]==anchor["baseline_receipt"] for item in related):
                    withheld+=1;continue
                if _utc(req["effective_from"])>_utc(now) or (req["effective_end"]["state"]=="at" and
                        _utc(req["effective_end"]["at"])<=_utc(now)):
                    withheld+=1;continue
                try:
                    live=self._selection(req,now,now)
                    if live!=selected:raise InvalidApproval("Relationship changed.")
                except (InvalidApproval,DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
                    withheld+=1;continue
                a,b=self._node(live["source"]),self._node(live["target"])
                for node in (a,b):
                    _require(node["id"] not in nodes or nodes[node["id"]]==node,"Endpoint changed.")
                    nodes[node["id"]]=node
                edge={"id":stored["receipt"],"from":a["id"],"to":b["id"],"label":"depends on",
                      "citation":live["proof"]["reference"],"wording":req["wording"]}
                direction="outgoing" if a["id"]==root else "incoming"
                paths.append({"direction":direction,"hops":[edge]})
                pins[stored["receipt"]]=live["proof"]
        # Bounded snapshot ties actual current exact root and all eligible rows,
        # including inaccessible receipt identities, to the requested owner view.
        digest=_digest({"root":root_node,"version":version,"paths":paths,"withheld":withheld,"incomplete":incomplete})
        return {"root":root_node,"nodes":nodes,"paths":paths,"pins":pins,"snapshot":digest,
                "incomplete":incomplete or bool(withheld),"withheld":withheld}

    def _scope_token(self,product,scope,root):
        return _digest({"policy":_POLICY,"session":self.approval.session,"product":product,"root":root,
                        "snapshot":scope["snapshot"],"knownAt":scope["knownAt"],"effectiveAt":scope["effectiveAt"]})

    def _validated_graph(self,data,path):
        scope=data["scope"]; root=data["root"]
        _exact(scope,{"product","authority","snapshot","knownAt","effectiveAt"})
        product=_hex(scope["product"]); _hex(scope["snapshot"],64);_hex(scope["authority"],64)
        _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,"Outside product.")
        now=self._now()
        _require(scope["knownAt"]==scope["effectiveAt"] and _utc(scope["knownAt"])<=_utc(now),"Ordinary current view only.")
        _require(scope["authority"]==self._scope_token(product,scope,root),"Relationship view scope differs.")
        graph=self._graph(product,root,path,now)
        _require(scope["snapshot"]==graph["snapshot"],"Relationship view changed.")
        return scope,root,graph

    def _cursor(self,scope,root,offset):
        # Cursor is scoped and immutable. Renderer cannot invent continuation
        # from another root or old view even if the numeric offset matches.
        return str(offset)+"."+_digest({"authority":scope["authority"],"session":self.approval.session,"root":root,"offset":offset})

    def _page(self,data,path):
        _exact(data,{"scope","root","cursor","limit"})
        scope,root,graph=self._validated_graph(data,path)
        _require(type(data["limit"]) is int and data["limit"]==_PAGE_LIMIT,"Unsupported relationship page size.")
        cursor=data["cursor"];offset=0
        if cursor is not None:
            _require(type(cursor) is str and len(cursor)<=80,"Invalid cursor.")
            number=cursor.split(".",1)[0]
            _require(number.isascii() and number.isdecimal() and len(number)<=3,"Invalid cursor.")
            offset=int(number)
            _require(offset>0 and offset%_PAGE_LIMIT==0 and cursor==self._cursor(scope,root,offset),"Invalid continuation.")
        paths=graph["paths"]
        _require(offset<=len(paths) and (not offset or offset<len(paths)),"Continuation unavailable.")
        offered=paths[offset:offset+_PAGE_LIMIT]
        ids={root}
        for path_row in offered:
            ids.update((path_row["hops"][0]["from"],path_row["hops"][0]["to"]))
        next_offset=offset+len(offered)
        more=next_offset<len(paths)
        result={"state":"relationship_page","scope":scope,"root":root,
                "nodes":[node for key,node in graph["nodes"].items() if key in ids],"paths":offered,
                "mode":"direct_only","incomplete":graph["incomplete"] or more,
                "omitted":len(paths)-next_offset+graph["withheld"]}
        if more:result["next"]=self._cursor(scope,root,next_offset)
        return result

    def __call__(self,operation,data):
        try:
            path=_private_file(self.approval.root,_FILE)
            if operation=="list_relationship_context":
                _exact(data,{"product"})
                catalog=FeatureOwner(self.approval)._catalog(_hex(data["product"]),self._now(),None)
                return {**catalog,"state":"relationship_context"}
            if operation=="prepare_relationship_view":
                _exact(data,{"product","case_id","baseline_receipt"})
                product=_hex(data["product"])
                _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,"Outside product.")
                root=_json([_hex(data["case_id"]),_hex(data["baseline_receipt"])])
                now=self._now();graph=self._graph(product,root,path,now)
                scope={"product":product,"snapshot":graph["snapshot"],"knownAt":now,"effectiveAt":now}
                scope["authority"]=self._scope_token(product,scope,root)
                return {"state":"relationship_view","scope":scope,"root":root}
            if operation=="read_relationship_page":return self._page(data,path)
            if operation=="read_relationship_citation":
                _exact(data,{"scope","root","receipt"})
                scope,root,graph=self._validated_graph(data,path)
                pin=graph["pins"].get(_hex(data["receipt"]))
                return {"state":"relationship_citation","receipt":data["receipt"],"proof":pin} if pin else _UNKNOWN
            if operation in ("prepare_relationship","approve_relationship"):
                approve=operation=="approve_relationship"
                fields=_REQUEST|({"choice","attempt","review_digest"} if approve else set())
                _exact(data,fields)
                request={k:data[k] for k in _REQUEST}
                product=self._request(request)
                digest=_digest(request)
                now=self._now()
                if approve:
                    _require(data["choice"]=="approve_dependency","No implicit relation admission.")
                    attempt,review=_hex(data["attempt"]),_hex(data["review_digest"],64)
                if path.exists():
                    with closing(self.approval._open(path,read_only=True)) as db:
                        self._check_db(db)
                        if approve:
                            recovered=self._existing(db,product,attempt,digest,review)
                            if recovered:return recovered
                        existing=db.execute("SELECT * FROM relationship_admissions WHERE product=? AND request_digest=?",
                                            (product,digest)).fetchone()
                        if existing:
                            recorded=self._read_row(existing)
                            # An existing immutable receipt is historical; do
                            # not imply that its endpoints are still current.
                            return {"state":"already_recorded","receipt":recorded["receipt"],
                                    "recorded_at":recorded["recorded_at"]}
                        duplicate=db.execute("SELECT 1 FROM relationship_admissions WHERE product=? AND edge_key=?",
                                             (product,_edge_key(request))).fetchone()
                        if duplicate:return _UNAVAILABLE
                prepared=self._prepare(request,now)
                if not approve:return prepared
                if data["review_digest"]!=prepared["review_digest"]:return {"state":"review_again"}
                created=None
                if not path.exists():
                    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as file:
                        created=os.fstat(file.fileno())
                try:
                    with closing(self.approval._open(path)) as db:
                        db.execute("BEGIN IMMEDIATE")
                        try:
                            if created is not None:
                                db.execute(_SCHEMA)
                                db.execute("PRAGMA user_version=1")
                            self._check_db(db)
                            # Single workspace writer serializes this adapter with
                            # draft/evidence/approval changes. Re-observe all inputs
                            # inside the admission transaction before append.
                            recorded=self._now()
                            checked=self._prepare(request,recorded)
                            _require(checked["review_digest"]==review,"Review is stale.")
                            latest=db.execute("SELECT max(recorded_at) FROM relationship_admissions WHERE product=?",(product,)).fetchone()[0]
                            _require(latest is None or _utc(recorded)>=_utc(latest),"Owner clock moved backward.")
                            receipt=uuid4().hex
                            selected=checked["selection"]
                            db.execute("INSERT INTO relationship_admissions VALUES (?,?,?,?,?,?,?,?,?)",
                                       (product,receipt,attempt,digest,review,recorded,_json(selected),_digest(selected),_edge_key(request)))
                            db.execute("COMMIT")
                        except BaseException:
                            db.execute("ROLLBACK")
                            raise
                except BaseException:
                    # Only remove a journal exclusively created by this failed
                    # call, with the same inode and proven empty rolled-back
                    # schema. Never discard an existing or ambiguous receipt.
                    if created is not None:
                        try:
                            info=path.lstat()
                            if (info.st_dev,info.st_ino)==(created.st_dev,created.st_ino):
                                with closing(self.approval._open(path,read_only=True)) as empty:
                                    unused=(empty.execute("PRAGMA user_version").fetchone()==(0,) and
                                        empty.execute("SELECT count(*) FROM sqlite_schema").fetchone()==(0,))
                                if unused:
                                    path.unlink()
                        except (OSError,sqlite3.Error,InvalidApproval):
                            pass
                    raise
                return {"state":"recorded","receipt":receipt,"recorded_at":recorded,"selection":selected}
            if operation not in ("read_relationship","recover_relationship_receipt"):return _UNAVAILABLE
            _exact(data,{"product","receipt","recorded_at","effective_at"} if operation=="read_relationship"
                   else {"product","attempt"})
            product=_hex(data["product"])
            _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,
                     "Outside local product.")
            if not path.exists():return _UNKNOWN
            with closing(self.approval._open(path,read_only=True)) as db:
                self._check_db(db)
                if operation=="recover_relationship_receipt":
                    row=db.execute("SELECT * FROM relationship_admissions WHERE product=? AND attempt=?",
                                   (product,_hex(data["attempt"]))).fetchone()
                    return self._read_row(row) or _UNKNOWN
                row=db.execute("SELECT * FROM relationship_admissions WHERE product=? AND receipt=?",
                               (product,_hex(data["receipt"]))).fetchone()
            saved=self._read_row(row)
            if saved is None:return _UNKNOWN
            recorded,effective=(_utc(data[k]) for k in ("recorded_at","effective_at"))
            _require(recorded<=_utc(self._now()) and effective<=_utc(self._now()),"No future relationship assertion.")
            selection=saved["selection"]; request=selection["request"]
            end=request["effective_end"]
            if recorded<_utc(saved["recorded_at"]) or effective<_utc(request["effective_from"]) or (
                    end["state"]=="at" and effective>=_utc(end["at"])):return _UNKNOWN
            try:
                live=self._selection(request,_stamp(recorded),_stamp(effective))
                if live!=selection:return {"state":"needs_review"}
            except (InvalidApproval,DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
                return {"state":"needs_review"}
            return {**saved,"state":"applicable","recorded_through":_stamp(recorded),"effective_at":_stamp(effective)}
        except (InvalidApproval,DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
            return _UNAVAILABLE
