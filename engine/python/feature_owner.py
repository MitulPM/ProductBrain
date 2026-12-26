"""Owner-defined feature membership, not approval or product inference.

Only a serialized authenticated desktop owner may call this adapter. A
feature attaches two independently accepted case revisions and either no
observations or two exact owner-labelled reports. It never changes either baseline or interprets
reports as policy, nor creates a new approval.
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
    from .draft_store import _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MissingRevision, MAX_SOURCE
    from .local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc
    from .claim_conflict import Claim, Proof, compare_claims
    from .evidence_provenance import PassageKey
    from .history_clock import instant
    from .scoped_retrieval import words, _rank, MAX_TEXT
else:
    from approval_owner import ApprovalOwner
    from draft_store import _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import DamagedRevision, EvidenceReader, InvalidLocator, MissingRevision, MAX_SOURCE
    from local_approval_store import InvalidApproval, _digest, _exact, _hex, _json, _require, _text, _utc
    from claim_conflict import Claim, Proof, compare_claims
    from evidence_provenance import PassageKey
    from history_clock import instant
    from scoped_retrieval import words, _rank, MAX_TEXT

_FILE="local-features-v1.sqlite3"
_POLICY="owner-feature-membership-v1"
_FIELDS={"product","title","general","exception","reports"}
OPERATIONS=frozenset({"list_features","prepare_feature","approve_feature","read_feature","read_current_feature","recover_feature_receipt","search_feature_approved_passages"})
_UNAVAILABLE={"state":"unavailable"}
_UNKNOWN={"state":"unknown"}
_SCHEMA="""CREATE TABLE feature_membership (
 product TEXT NOT NULL, feature TEXT NOT NULL, receipt TEXT NOT NULL, attempt TEXT NOT NULL,
 request_digest TEXT NOT NULL, review_digest TEXT NOT NULL, recorded_at TEXT NOT NULL,
 body TEXT NOT NULL, digest TEXT NOT NULL, membership_key TEXT NOT NULL,
 PRIMARY KEY(product,feature), UNIQUE(product,receipt), UNIQUE(product,attempt),
 UNIQUE(product,request_digest), UNIQUE(product,membership_key)
)"""


def _stamp(dt,precision="microseconds"):
    return dt.astimezone(timezone.utc).isoformat(timespec=precision).replace("+00:00","Z")


def _membership_key(request):
    # An immutable feature record cannot silently replace another association
    # of these exact case identities. Revision review is a future operation.
    return _digest({"general":request["general"]["case_id"],"exception":request["exception"]["case_id"]})


class FeatureOwner:
    def __init__(self,approval_owner):
        _require(isinstance(approval_owner,ApprovalOwner),"Authenticated local owner required.")
        self.approval=approval_owner

    def _now(self):
        now=(self.approval.clock or (lambda:datetime.now(timezone.utc)))()
        _require(isinstance(now,datetime) and now.tzinfo is not None,"Trusted time required.")
        return now

    def _request(self,data):
        _exact(data,_FIELDS)
        product=_hex(data["product"])
        _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,
                 "Outside current local product.")
        _text(data["title"],160)
        for role in ("general","exception"):
            endpoint=data[role]
            _exact(endpoint,{"case_id","baseline_receipt"})
            _hex(endpoint["case_id"]);_hex(endpoint["baseline_receipt"])
        _require(data["general"]["case_id"]!=data["exception"]["case_id"],"Choose two distinct cases.")
        _require(type(data["reports"]) is list and len(data["reports"]) in (0,2),"Choose no reports or two explicit reports.")
        _json(data)
        return product

    def _case(self,product,endpoint,recorded,effective):
        baseline=self.approval("read_baseline",{"product":product,"case_id":endpoint["case_id"],
                               "recorded_at":recorded,"effective_at":effective})
        _require(baseline.get("state")=="accepted" and baseline.get("receipt")==endpoint["baseline_receipt"],
                 "Accepted case revision is no longer applicable.")
        basis,meta=baseline["selection"]["basis"],baseline["selection"]["metadata"]
        _require((basis["product"],basis["case_id"],basis["incarnation"])==
                 (product,endpoint["case_id"],self.approval.workspace_binding),"Case scope differs.")
        return {"case_id":basis["case_id"],"receipt":baseline["receipt"],"version":baseline["version"],
                "recorded_at":baseline["recorded_at"],"name":basis["draft_case"]["name"],
                "metadata":meta, "pins":basis["pins"],"draft_receipt":basis["draft_receipt"],
                "approval_digest":_digest(baseline["selection"])}

    def _proof(self,product,citation):
        _exact(citation,{"reference","start_line","end_line"})
        ref=citation["reference"]
        start,end=citation["start_line"],citation["end_line"]
        _require(type(start) is int and type(end) is int and 1<=start<=end<=20000,"Exact report span required.")
        path=_private_file(self.approval.root,"evidence-v1.sqlite3")
        with closing(_readonly(path)) as db:
            reader=EvidenceReader(db)
            size=reader.byte_length(product,ref)
            _require(type(size) is int and 0<size<=MAX_SOURCE,"Report size unavailable.")
            passage=reader.passage(product,ref,start,end)
            superseded=reader._has_table("explicit_evidence_revisions") and db.execute(
                "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                (product,ref)).fetchone()
            _require(not superseded and passage["reference"]==ref and bool(passage["raw"]),"Exact current report unavailable.")
            return {**citation,"source_id":_hex(passage["source_id"]),"digest":sha256(passage["raw"]).hexdigest()}

    def _report(self,product,report,recorded):
        _exact(report,{"citation","statement","cohort","start","end","predicate","unit","polarity"})
        _text(report["statement"])
        cohort=report["cohort"]
        _require(type(cohort) is list and 1<=len(cohort)<=16 and len(set(cohort))==len(cohort),
                 "Explicit canonical audience labels required.")
        for member in cohort:_text(member,120)
        # Report dates are entered observations, never used as the recorded clock.
        start,end=instant(report["start"]),instant(report["end"])
        _require(start<end<=recorded,"Report window must be explicitly completed.")
        proof=self._proof(product,report["citation"])
        revision=_digest({"report":report,"proof":proof})
        claim=Claim(product,report["predicate"],revision,frozenset(cohort),start,end,
                    recorded,report["unit"],report["polarity"],PassageKey(
                        proof["reference"],proof["start_line"],proof["end_line"]))
        return {"report":report,"proof":proof,"revision":revision},claim

    def _selection(self,data,recorded,effective):
        product=self._request(data)
        general=self._case(product,data["general"],recorded,effective)
        exception=self._case(product,data["exception"],recorded,effective)
        general_groups=general["metadata"]["conditions"]
        exception_groups=exception["metadata"]["conditions"]
        # A strict structured narrowing only: no parsing labels, free-text
        # entailment or inference of a global replacement.
        _require(len(general_groups)==len(exception_groups)==1,"Explicit single structured groups required.")
        outer,inner=general_groups[0],exception_groups[0]
        _require("condition" not in outer and "condition" not in inner and set(outer)<set(inner)
                 and all(inner[k]==v for k,v in outer.items()),"Exception is not an exact structural narrowing.")
        _require(_utc(exception["recorded_at"])>_utc(general["recorded_at"]) and
                 _utc(exception["metadata"]["effective_from"])>=_utc(general["metadata"]["effective_from"]),
                 "Exception is not explicitly newer.")
        if not data["reports"]:
            return {"policy":_POLICY,"owner":self.approval.workspace_binding,"request":data,
                    "general":general,"exception":exception,"reports":[],
                    "comparison":{"state":"no_reports","policy_changed":False}}
        prepared_reports,claims=zip(*(self._report(product,report,_stamp(_utc(recorded),"seconds")) for report in data["reports"]))
        first,second=prepared_reports
        _require(first["proof"]["source_id"]!=second["proof"]["source_id"] and
                 first["proof"]["digest"]!=second["proof"]["digest"],"Two different exact attached sources required.")
        a,b=claims
        _require(a.cohort==b.cohort and a.start==b.start and a.end==b.end and a.predicate==b.predicate
                 and a.unit is not None and a.unit==b.unit and type(a.polarity) is bool and type(b.polarity) is bool
                 and a.polarity!=b.polarity,"Reports must be opposing observations in exactly comparable context.")
        by_revision={item["revision"]:item for item in prepared_reports}
        def verify(p,revision,passage):
            item=by_revision.get(revision)
            if p!=product or item is None:return None
            proof=item["proof"]
            if (passage.reference,passage.first,passage.last)!=(proof["reference"],proof["start_line"],proof["end_line"]):
                return None
            if self._proof(product,item["report"]["citation"])!=proof:return None
            # Two source identities do not prove independent real origins.
            return Proof("observation",None)
        comparison=compare_claims(product,a,b,known_at=_stamp(_utc(recorded),"seconds"),verify=verify)
        _require(comparison.get("state")=="open_question" and comparison.get("policy_changed") is False,
                 "Report conflict did not resolve to an Open question.")
        return {"policy":_POLICY,"owner":self.approval.workspace_binding,"request":data,
                "general":general,"exception":exception,"reports":list(prepared_reports),"comparison":comparison}

    def _prepare(self,data,now):
        selected=self._selection(data,now,now)
        return {"state":"review_required","selection":selected,
                "review_digest":_digest({"review_session":self.approval.session,"selection":selected})}

    def _check_db(self,db):
        _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported feature store.")
        _require(db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='feature_membership'").fetchone()==(_SCHEMA,),
                 "Unexpected feature store schema.")

    def _record(self,row):
        if row is None:return None
        product,feature,receipt,attempt,request_digest,review_digest,recorded,body,digest,key=row
        selected=json.loads(body)
        _require(_digest(selected)==digest and _digest(selected["request"])==request_digest
                 and selected["request"]["product"]==product and _membership_key(selected["request"])==key
                 and selected["policy"]==_POLICY and selected["owner"]==self.approval.workspace_binding,"Feature receipt damaged.")
        for value in (feature,receipt,attempt):_hex(value)
        _hex(review_digest,64);_utc(recorded)
        return {"state":"recorded","feature":feature,"receipt":receipt,"recorded_at":recorded,"selection":selected}

    def _recorded_origin(self,product,locator):
        """Read explicitly classified full-source lineage, never infer from a filename.

        A report span may use a reviewed whole-source classification only while
        its exact source and retained origin chain still verify. No history or
        authority is changed by this projection.
        """
        path=_private_file(self.approval.root,"evidence-v1.sqlite3")
        try:
            with closing(_readonly(path)) as db:
                reader=EvidenceReader(db)
                if not all(reader._has_table(t) for t in ("local_lineage_pins","evidence_origins")):
                    return None
                raw=reader.passage(product,locator["reference"])
                if raw["source_id"]!=locator["source_id"] or self._proof(product,{k:locator[k] for k in ("reference","start_line","end_line")})!=locator:
                    return None
                key=(locator["reference"],1,raw["lines"])
                seen=set(); origin=None
                for _ in range(16):
                    if key in seen:return None
                    seen.add(key)
                    row=db.execute("""SELECT o.origin,o.relation,o.parent,o.parent_first,o.parent_last,p.source,p.digest
                       FROM evidence_origins o JOIN local_lineage_pins p USING(product,reference,first,last)
                       WHERE o.product=? AND o.reference=? AND o.first=? AND o.last=?""",(product,*key)).fetchone()
                    if row is None:return None
                    stored,relation,parent,first,last,source,digest=row
                    exact=reader.passage(product,key[0],key[1],key[2])
                    if (exact["source_id"],exact["content_sha"])!=(source,digest):return None
                    if len(seen)==1:origin=stored
                    if stored!=origin:return None
                    if relation=="original":
                        return origin if parent is None and origin==source else None
                    if relation not in ("derivation","correction") or parent is None:return None
                    if relation=="correction" and reader.prior_of(product,key[0])!=parent:return None
                    key=(parent,first,last)
        except (OSError,sqlite3.Error,ValueError,InvalidApproval,DamagedRevision,MissingRevision,InvalidLocator,KeyError,TypeError):
            return None
        return None

    def _view(self,saved,recorded,effective):
        selected=saved["selection"]
        def cohort(conditions):
            return " · ".join(f"{key}: {value}" for key,value in sorted(conditions[0].items()))
        rows=[]
        for role in ("general","exception"):
            case=selected[role]
            meta=case["metadata"]
            label=("General case · " if role=="general" else "Scoped exception · ")+cohort(meta["conditions"])
            evidence=[pin["reference"] for pin in case["pins"]]
            rows.append({"kind":"behavior","id":case["case_id"],"revision":case["receipt"],"cohort":label,
                         "statement":meta["outcome"],"evidence":evidence})
            for index,text in enumerate(meta["protections"]["items"]):
                rows.append({"kind":"protection","id":case["case_id"]+":protection:"+str(index),"revision":case["receipt"],
                             "cohort":label,"statement":text,"evidence":evidence})
            rows.append({"kind":"version","id":case["case_id"]+":version","revision":case["receipt"],"cohort":label,
                         "statement":f"Accepted case version {case['version']}, recorded {case['recorded_at']}.",
                         "window":meta["effective_from"],"evidence":evidence})
        for item in selected["reports"]:
            report=item["report"]
            rows.append({"kind":"report","id":item["proof"]["source_id"],"revision":item["revision"],
                         "cohort":" · ".join(report["cohort"]),"statement":report["statement"],
                         "window":report["start"]+" – "+report["end"],"evidence":[item["proof"]["reference"]]})
        baseline={"workspace":self.approval.workspace_binding,"product":selected["request"]["product"],
                  "feature":saved["feature"],"revision":saved["receipt"],"knownAt":recorded,
                  "effectiveAt":effective,"authority":_POLICY}
        return {"state":"feature","feature":saved["feature"],"receipt":saved["receipt"],
                "conflict":selected["comparison"],"report_contexts":[{"revision":item["revision"],**{key:item["report"][key] for key in ("predicate","cohort","start","end","unit","polarity")}} for item in selected["reports"]],"report_locators":[item["proof"] for item in selected["reports"]],
                "case_locators":[pin for role in ("general","exception") for pin in selected[role]["pins"]],
                "view":{"baseline":baseline,"title":selected["request"]["title"],"promise":None,
                        "rows":rows,"coverage":"partial","mayPrepareWhatIf":False}}

    def _catalog(self,product,now,path):
        _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,"Outside product.")
        cases=[];sources=[];features=[];partial=False
        approvals=_private_file(self.approval.root,"local-approvals-v1.sqlite3")
        if approvals.exists():
            with closing(self.approval._open(approvals,read_only=True)) as db:
                _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported approval journal.")
                ids=db.execute("SELECT DISTINCT case_id FROM approvals WHERE product=? ORDER BY case_id LIMIT 21",(product,)).fetchall()
            partial|=len(ids)>20
            for (case,) in ids[:20]:
                live=self.approval("read_baseline",{"product":product,"case_id":case,"recorded_at":now,"effective_at":now})
                if live.get("state")!="accepted":continue
                selection=live["selection"]; metadata=selection["metadata"]
                cases.append({"case_id":_hex(case),"baseline_receipt":_hex(live["receipt"]),
                              "name":selection["basis"]["draft_case"]["name"],"conditions":metadata["conditions"],
                              "outcome":metadata["outcome"],"recorded_at":live["recorded_at"]})
        evidence=_private_file(self.approval.root,"evidence-v1.sqlite3")
        if evidence.exists():
            with closing(_readonly(evidence)) as db:
                reader=EvidenceReader(db)
                if reader._has_table("evidence_revisions"):
                    rows=db.execute("SELECT revision,source_id,caption FROM evidence_revisions WHERE product=? ORDER BY caption,revision LIMIT 33",(product,)).fetchall()
                    partial|=len(rows)>32
                    for revision,source,caption in rows[:32]:
                        ref=revision+"#text"
                        if reader._has_table("explicit_evidence_revisions") and db.execute(
                            "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",(product,ref)).fetchone():continue
                        sources.append({"reference":ref,"source_id":_hex(source),"caption":caption})
        if path is not None and path.exists():
            with closing(self.approval._open(path,read_only=True)) as db:
                self._check_db(db)
                rows=db.execute("SELECT * FROM feature_membership WHERE product=? ORDER BY recorded_at DESC LIMIT 21",(product,)).fetchall()
                partial|=len(rows)>20
                for row in rows[:20]:
                    entry=self._record(row)
                    features.append({"feature":entry["feature"],"receipt":entry["receipt"],
                                     "title":entry["selection"]["request"]["title"]})
        result={"state":"feature_catalog","product":product,"cases":cases,"sources":sources,"features":features,"partial":partial}
        _require(len(json.dumps(result,ensure_ascii=True).encode("ascii"))<=200000,"Catalog exceeds response budget.")
        return result

    def _search_approved(self,path,data,now):
        """Rank only exact currently admitted feature-case pins, no model or persisted index."""
        _exact(data,{"product","feature","receipt","case_id","query"})
        product,feature,receipt,case_id=(_hex(data[k]) for k in ("product","feature","receipt","case_id"))
        _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,
                 "Outside current local product.")
        query=data["query"]
        _require(type(query) is str and 1<=len(query)<=192 and "\0" not in query,"Bounded lexical query required.")
        terms=list(dict.fromkeys(words(query)))
        _require(1<=len(terms)<=12 and all(len(term)<=48 for term in terms),"One to twelve search terms required.")
        if not path.exists():return _UNAVAILABLE
        with closing(self.approval._open(path,read_only=True)) as db:
            self._check_db(db)
            saved=self._record(db.execute("SELECT * FROM feature_membership WHERE product=? AND feature=? AND receipt=?",
                                          (product,feature,receipt)).fetchone())
        if saved is None or _utc(saved["recorded_at"])>_utc(now):return _UNAVAILABLE
        selected=saved["selection"]
        if self._selection(selected["request"],now,now)!=selected:return _UNAVAILABLE
        cases=(selected["general"],selected["exception"])
        anchor=next((case for case in cases if case["case_id"]==case_id),None)
        if anchor is None or anchor["metadata"]["exclusions"]["state"]!="none":return _UNAVAILABLE
        # This scope is an exact owner-recorded feature membership and
        # selected case condition, not a claim about a real customer. Only
        # explicit typed conjunctions are considered. Missing dimensions,
        # free text or unknown/recorded exclusions are not guessed.
        situation=anchor["metadata"]["conditions"][0]
        candidates=[];withheld=0
        evidence=_private_file(self.approval.root,"evidence-v1.sqlite3")
        with closing(_readonly(evidence)) as db:
            reader=EvidenceReader(db)
            for case in cases:
                meta=case["metadata"]
                groups=meta["conditions"]
                if (meta["exclusions"]["state"]!="none" or len(groups)!=1 or
                        "condition" in groups[0] or not all(situation.get(key)==value for key,value in groups[0].items())):
                    withheld+=1
                    continue
                for pin in case["pins"]:
                    locator={key:pin[key] for key in ("reference","start_line","end_line")}
                    exact=reader.passage(product,**locator)
                    raw=exact["raw"]
                    # A resource limit cannot silently drop an eligible
                    # candidate before ranking. Refuse this entire query.
                    _require(0<len(raw)<=MAX_TEXT and exact["source_id"]==pin["source_id"]
                             and sha256(raw).hexdigest()==pin["digest"],"Exact admitted passage unavailable.")
                    result={**locator,"source_id":pin["source_id"],"digest":pin["digest"],
                            "case_id":case["case_id"],"baseline_receipt":case["receipt"],"caption":exact["caption"]}
                    candidates.append((result," ".join(words(raw.decode("utf-8")))))
        _require(0<len(candidates)<=32,"Bounded admitted passages required.")
        pattern=" OR ".join(f'"{term}"' for term in terms)
        # Scope and applicability admission completed before creating this
        # ephemeral lexical candidate index. No unknown/outside text may
        # influence rank, corpus statistics or the final limit.
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE admitted USING fts5(body,tokenize='unicode61 remove_diacritics 0')")
            db.create_function("scoped_rank",2,_rank,deterministic=True)
            db.executemany("INSERT INTO admitted(rowid,body) VALUES (?,?)",
                           ((index+1,body) for index,(_,body) in enumerate(candidates)))
            matches=db.execute("""SELECT rowid,scoped_rank(body,?) AS score FROM admitted
                WHERE admitted MATCH ? AND score>0 ORDER BY score DESC,rowid LIMIT 13""",
                (" ".join(terms),pattern)).fetchall()
        # Recheck current exact receipt/feature and every immutable source
        # basis, including expiry, before exposing any result.
        final_now=_stamp(self._now())
        if self._selection(selected["request"],final_now,final_now)!=selected:return _UNAVAILABLE
        return {"state":"feature_passage_matches","product":product,"feature":feature,"receipt":receipt,
                "case_id":case_id,"hits":[{**candidates[index-1][0],"rank":rank} for index,rank in matches[:12]],
                "withheld_cases":withheld,"truncated":len(matches)>12}

    def __call__(self,operation,data):
        try:
            path=_private_file(self.approval.root,_FILE)
            now=_stamp(self._now())
            if operation=="search_feature_approved_passages":
                return self._search_approved(path,data,now)
            if operation=="list_features":
                _exact(data,{"product"})
                return self._catalog(_hex(data["product"]),now,path)
            if operation=="read_current_feature":
                _exact(data,{"product","feature","receipt"})
                request={**data,"recorded_at":now,"effective_at":now}
                result=self("read_feature",request)
                if result.get("state")!="feature":return result
                origins=[self._recorded_origin(data["product"],loc) for loc in result["report_locators"]]
                # The independent classification is current owner-local provenance,
                # not a change to the immutable saved feature review.
                if self("read_feature",request)!=result or origins!=[self._recorded_origin(data["product"],loc) for loc in result["report_locators"]]:
                    return {"state":"needs_review"}
                if not origins:return result
                result["conflict"]={**result["conflict"],"source_independence":
                    ("unknown" if None in origins else "shared" if origins[0]==origins[1] else "distinct_recorded_origins")}
                return result
            if operation in ("prepare_feature","approve_feature"):
                approve=operation=="approve_feature"
                _exact(data,_FIELDS|({"choice","attempt","review_digest"} if approve else set()))
                request={k:data[k] for k in _FIELDS}
                product=self._request(request)
                digest=_digest(request)
                if approve:
                    _require(data["choice"]=="approve_feature_membership","No implicit feature admission.")
                    attempt,review=_hex(data["attempt"]),_hex(data["review_digest"],64)
                if path.exists():
                    with closing(self.approval._open(path,read_only=True)) as db:
                        self._check_db(db)
                        if approve:
                            row=db.execute("SELECT * FROM feature_membership WHERE product=? AND attempt=?",(product,attempt)).fetchone()
                            if row is not None:
                                _require(row[4]==digest and row[5]==review,"Attempt belongs to another review.")
                                return self._record(row)
                        row=db.execute("SELECT * FROM feature_membership WHERE product=? AND request_digest=?",(product,digest)).fetchone()
                        if row is not None:
                            existing=self._record(row)
                            return {"state":"already_recorded","feature":existing["feature"],"receipt":existing["receipt"]}
                        if db.execute("SELECT 1 FROM feature_membership WHERE product=? AND membership_key=?",(product,_membership_key(request))).fetchone():
                            return _UNAVAILABLE
                prepared=self._prepare(request,now)
                if not approve:return prepared
                if review!=prepared["review_digest"]:return {"state":"review_again"}
                created=None
                if not path.exists():
                    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as file:
                        created=os.fstat(file.fileno())
                try:
                    with closing(self.approval._open(path)) as db:
                        db.execute("BEGIN IMMEDIATE")
                        try:
                            if created is not None:
                                db.execute(_SCHEMA);db.execute("PRAGMA user_version=1")
                            self._check_db(db)
                            recorded=_stamp(self._now())
                            check=self._prepare(request,recorded)
                            _require(check["review_digest"]==review,"Feature review changed.")
                            latest=db.execute("SELECT max(recorded_at) FROM feature_membership WHERE product=?",(product,)).fetchone()[0]
                            _require(latest is None or _utc(recorded)>=_utc(latest),"Owner clock moved backwards.")
                            feature,receipt=uuid4().hex,uuid4().hex
                            selected=check["selection"]
                            db.execute("INSERT INTO feature_membership VALUES (?,?,?,?,?,?,?,?,?,?)",
                                       (product,feature,receipt,attempt,digest,review,recorded,_json(selected),_digest(selected),_membership_key(request)))
                            db.execute("COMMIT")
                        except BaseException:
                            db.execute("ROLLBACK");raise
                except BaseException:
                    if created is not None:
                        try:
                            info=path.lstat()
                            if (info.st_dev,info.st_ino)==(created.st_dev,created.st_ino):
                                with closing(self.approval._open(path,read_only=True)) as db:
                                    unused=(db.execute("PRAGMA user_version").fetchone()==(0,) and
                                            db.execute("SELECT count(*) FROM sqlite_schema").fetchone()==(0,))
                                if unused:path.unlink()
                        except (OSError,sqlite3.Error,InvalidApproval):pass
                    raise
                return {"state":"recorded","feature":feature,"receipt":receipt,"recorded_at":recorded,"selection":selected}
            if operation not in ("read_feature","recover_feature_receipt"):return _UNAVAILABLE
            _exact(data,{"product","feature","receipt","recorded_at","effective_at"} if operation=="read_feature" else {"product","attempt"})
            product=_hex(data["product"])
            _require(_existing_product(_private_file(self.approval.root,"drafts-v1.sqlite3"))==product,"Outside product.")
            if not path.exists():return _UNKNOWN
            with closing(self.approval._open(path,read_only=True)) as db:
                self._check_db(db)
                if operation=="recover_feature_receipt":
                    return self._record(db.execute("SELECT * FROM feature_membership WHERE product=? AND attempt=?",
                                                   (product,_hex(data["attempt"]))).fetchone()) or _UNKNOWN
                saved=self._record(db.execute("SELECT * FROM feature_membership WHERE product=? AND feature=? AND receipt=?",
                                              (product,_hex(data["feature"]),_hex(data["receipt"]))).fetchone())
            if saved is None:return _UNKNOWN
            recorded,effective=(_utc(data[key]) for key in ("recorded_at","effective_at"))
            _require(recorded<=_utc(now) and effective<=_utc(now),"Future feature assertion not supported.")
            if recorded<_utc(saved["recorded_at"]):return _UNKNOWN
            try:
                live=self._selection(saved["selection"]["request"],_stamp(recorded),_stamp(effective))
                if live!=saved["selection"]:return {"state":"needs_review"}
            except (InvalidApproval,DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
                return {"state":"needs_review"}
            return self._view(saved,_stamp(recorded),_stamp(effective))
        except (InvalidApproval,DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError):
            return _UNAVAILABLE
