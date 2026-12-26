from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.feature_owner import FeatureOwner


class FeatureMembershipTest(TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.now=datetime(2026,12,22,10,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="a"*32,clock=lambda:self.now)
        self.features=FeatureOwner(self.owner)
        self.cases=["c"*32,"d"*32,"e"*32]
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            empty=drafts.initial()
            body=empty["body"]
            body["cases"]=[{"id":case,"name":name,"condition":condition,"outcome":outcome}
                           for case,name,condition,outcome in zip(self.cases,
                           ("Guest commenting","Enterprise exception","Unrelated editor"),
                           ("Guest","Enterprise guest","Paid editor"),
                           ("Guests may comment","Enterprise approval is required","Editor stays"))]
            body["active_case"]=self.cases[0]
            self.saved=drafts.save(empty["product"],empty["draft"],0,body)
        self.product=self.saved["product"]
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            store=EvidenceStore(db)
            self.raws=[b"General guest comment policy.\r\nExisting editor stays.\r\n",b"Enterprise exceptions require approval.\n",
                       b"Editor remains.\n",b"Guest comment succeeded in the pilot.\r\n",b"Guest comment did not succeed in the pilot.\n"]
            self.refs=[store.ingest(self.product,caption,raw) for caption,raw in zip(
                       ("General.md","Enterprise.md","Editor.md","Report.md","Report.md"),self.raws)]
        self.receipts=[]
        for index,case in enumerate(body["cases"]):
            self.now=datetime(2026,12,22,10+index,tzinfo=timezone.utc)
            conditions=({"role":"guest"},{"role":"guest","plan":"enterprise"},{"role":"editor"})[index]
            request={"product":self.product,"case_id":case["id"],"draft":self.saved["draft"],
                     "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
                     "locators":[{"reference":self.refs[index],"start_line":None,"end_line":None}],
                     "metadata":{"conditions":[conditions],"outcome":case["outcome"],
                      "protections":{"state":"recorded","items":["Existing editor stays."]} if index==0 else {"state":"none","items":[]},
                      "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                      "effective_from":"2026-12-22T09:00:00Z" if index==0 else "2026-12-22T10:30:00Z",
                      "effective_end":{"state":"open"}}}
            prepared=self.owner("prepare_baseline",request)
            self.assertEqual(prepared["state"],"review_required")
            result=self.owner("approve_baseline",{**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":str(index+1)*32})
            self.assertEqual(result["state"],"recorded")
            self.receipts.append(result["receipt"])
        self.now=datetime(2026,12,22,13,tzinfo=timezone.utc)
        self.request={"product":self.product,"title":"Guest commenting",
                      "general":{"case_id":self.cases[0],"baseline_receipt":self.receipts[0]},
                      "exception":{"case_id":self.cases[1],"baseline_receipt":self.receipts[1]},
                      "reports":[{"citation":{"reference":self.refs[index],"start_line":1,"end_line":1},
                                  "statement":statement,"cohort":["pilot-guests"],"start":"2026-12-21T00:00:00Z",
                                  "end":"2026-12-22T00:00:00Z","predicate":"comment-persisted",
                                  "unit":"boolean","polarity":polarity}
                                 for index,statement,polarity in ((3,"Guest comment succeeded",True),(4,"Guest comment failed",False))]}
        self.journal=self.root/"local-features-v1.sqlite3"

    def preview(self):
        return self.features("prepare_feature",self.request)

    def confirm(self,preview,**overrides):
        return self.features("approve_feature",{**self.request,"choice":"approve_feature_membership",
                              "attempt":"1"*32,"review_digest":preview["review_digest"],**overrides})

    def read(self,recorded,**overrides):
        return self.features("read_feature",{"product":self.product,"feature":recorded["feature"],
                            "receipt":recorded["receipt"],"recorded_at":"2026-12-22T13:00:00Z",
                            "effective_at":"2026-12-22T13:00:00Z",**overrides})

    def test_typed_reviewed_feature_retrieval_filters_before_ranking_and_limit(self):
        # Real owner-approved passages: late highest-ranked general scope,
        # a narrower scope full of tempting stronger matches, unrelated text,
        # and a pin which excludes otherwise stronger surrounding lines.
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            store=EvidenceStore(db)
            general=[self.refs[0]]+[store.ingest(self.product,f"General {index:02d}.md",b"Guest only.\r\n")
                                   for index in range(12)]
            winner=store.ingest(self.product,"Exact late safeguard.md",b"Not the pin: secret.\r\nGuest safeguard safeguard.\r\n")
            general.append(winner)
            narrow=[self.refs[1]]+[store.ingest(self.product,f"Enterprise {index:02d}.md",
                   b"Guest guest guest safeguard safeguard safeguard.\r\n") for index in range(13)]
            outside=store.ingest(self.product,"Unrelated high score.md",b"Guest guest guest safeguard safeguard safeguard.")
        for index,refs in enumerate((general,narrow)):
            self.now=datetime(2026,12,22,13+index,tzinfo=timezone.utc)
            data={"product":self.product,"case_id":self.cases[index],"draft":self.saved["draft"],
                "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
                "locators":[{"reference":ref,"start_line":2 if ref==winner else None,"end_line":2 if ref==winner else None} for ref in refs],
                "metadata":{"conditions":[{"role":"guest"} if index==0 else {"role":"guest","plan":"enterprise"}],
                "outcome":"Guests may comment" if index==0 else "Enterprise approval is required",
                "protections":{"state":"recorded","items":["Existing editor stays."]} if index==0 else {"state":"none","items":[]},
                "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                "effective_from":"2026-12-22T09:00:00Z" if index==0 else "2026-12-22T10:30:00Z",
                "effective_end":{"state":"open"}}}
            reviewed=self.owner("prepare_baseline",data)
            self.assertEqual(reviewed["state"],"review_required")
            added=self.owner("approve_baseline",{**data,"choice":"approve_selected","attempt":str(index+7)*32,"review_digest":reviewed["review_digest"]})
            self.assertEqual(added["state"],"recorded")
            self.request["general" if index==0 else "exception"]["baseline_receipt"]=added["receipt"]
        self.now=datetime(2026,12,22,15,tzinfo=timezone.utc)
        recorded=self.confirm(self.preview())
        self.assertEqual(recorded["state"],"recorded")
        scope={"product":self.product,"feature":recorded["feature"],"receipt":recorded["receipt"],"case_id":self.cases[0],"query":"guest safeguard"}
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        found=self.features("search_feature_approved_passages",scope)
        self.assertEqual((found["state"],len(found["hits"]),found["truncated"],found["withheld_cases"]),("feature_passage_matches",12,True,1))
        self.assertEqual((found["hits"][0]["reference"],found["hits"][0]["start_line"],found["hits"][0]["end_line"]),(winner,2,2))
        self.assertTrue(all(hit["reference"] in general and hit["case_id"]==self.cases[0] for hit in found["hits"]))
        self.assertEqual(self.features("search_feature_approved_passages",{**scope,"query":"secret"})["hits"],[])
        narrow_result=self.features("search_feature_approved_passages",{**scope,"case_id":self.cases[1]})
        self.assertEqual((narrow_result["withheld_cases"],narrow_result["truncated"]),(0,True))
        self.assertTrue(all(hit["reference"] in narrow and hit["case_id"]==self.cases[1] for hit in narrow_result["hits"]))
        self.assertNotIn(outside,[hit["reference"] for hit in narrow_result["hits"]])
        for mutation in ({"product":"1"*32},{"receipt":"1"*32},{"feature":"1"*32},{"case_id":self.cases[2]},{"query":" "},{"query":"()"}):
            self.assertEqual(self.features("search_feature_approved_passages",{**scope,**mutation}),{"state":"unavailable"})
        # Same ordinary authenticated desktop selector: no unauthenticated
        # recipient can read even an otherwise valid exact scope.
        import os,socket
        from engine.python.workspace_ipc import Identity,LocalPeerError,serve_hello,_base,_send_frame,_read_frame
        identity=Identity("1:1","a"*32,os.getpid())
        key="b"*32
        class SocketPair:
            def __init__(self,peer):self.peer=peer
            def accept(self):return self.peer,None
        frame={**_base(identity),"operation":"search_feature_approved_passages","nonce":"d"*32,"value":scope}
        for credentials in ({},{"key":"c"*32},{"key":key}):
            client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
            with client,server:
                _send_frame(client,{**frame,**credentials},limit=274432)
                if credentials.get("key")!=key:
                    with self.assertRaises(LocalPeerError):
                        serve_hello(SocketPair(server),identity,desktop_key=key,draft_action=self.features)
                else:
                    serve_hello(SocketPair(server),identity,desktop_key=key,draft_action=self.features)
                    self.assertEqual(_read_frame(client,274432)["value"],found)
        fresh=FeatureOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        self.assertEqual(fresh("search_feature_approved_passages",scope),found)
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")},before)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Correction.md",b"Corrected.",winner)
        self.assertEqual(fresh("search_feature_approved_passages",scope),{"state":"unavailable"})

    def _unclassified_exclusion(self,exclusions):
        self.now=datetime(2026,12,22,14,tzinfo=timezone.utc)
        data={"product":self.product,"case_id":self.cases[1],"draft":self.saved["draft"],
              "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
              "locators":[{"reference":self.refs[1],"start_line":None,"end_line":None}],
              "metadata":{"conditions":[{"role":"guest","plan":"enterprise"}],"outcome":"Enterprise approval is required",
                          "protections":{"state":"none","items":[]},"exclusions":exclusions,
                          "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-22T10:30:00Z",
                          "effective_end":{"state":"open"}}}
        review=self.owner("prepare_baseline",data)
        record=self.owner("approve_baseline",{**data,"choice":"approve_selected","attempt":"7"*32,"review_digest":review["review_digest"]})
        self.assertEqual(record["state"],"recorded")
        self.request["exception"]["baseline_receipt"]=record["receipt"]
        self.now=datetime(2026,12,22,15,tzinfo=timezone.utc)
        feature=self.confirm(self.preview())
        self.assertEqual(feature["state"],"recorded")
        scope={"product":self.product,"feature":feature["feature"],"receipt":feature["receipt"],"case_id":self.cases[0],"query":"guest"}
        search=self.features("search_feature_approved_passages",scope)
        self.assertEqual(search["withheld_cases"],1)
        self.assertTrue(search["hits"] and all(hit["case_id"]==self.cases[0] for hit in search["hits"]))
        self.assertEqual(self.features("search_feature_approved_passages",{**scope,"case_id":self.cases[1]}),{"state":"unavailable"})

    def test_unknown_exclusions_are_not_inferred_empty(self):
        self._unclassified_exclusion({"state":"unknown","items":[]})

    def test_recorded_free_text_exclusions_are_not_parsed_or_assumed_absent(self):
        self._unclassified_exclusion({"state":"recorded","items":["Enterprise invitations before change."]})

    def test_current_conflict_origin_and_context_is_read_only_and_scope_bound(self):
        from engine.python.ordinary_evidence_lineage import action
        record=self.confirm(self.preview())
        scope={"product":self.product,"feature":record["feature"],"receipt":record["receipt"]}
        first=self.features("read_current_feature",scope)
        self.assertEqual(first["conflict"]["source_independence"],"unknown")
        binding={k:self.saved[k] for k in ("product","draft","revision","receipt")}
        binding["case_id"]=self.cases[0]
        options=action(self.root,"list_evidence_lineage",{"product":self.product},approval_owner=self.owner)
        source={x["reference"]:{k:x[k] for k in ("reference","source_id","content_sha")} for x in options["sources"]}
        for ref in self.refs[3:]:
            result=action(self.root,"record_evidence_lineage",{"binding":binding,"source":source[ref],"relation":"independent","parent":None},approval_owner=self.owner)
            self.assertEqual(result["state"],"lineage")
        sealed={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        confirmed=self.features("read_current_feature",scope)
        self.assertEqual(confirmed["conflict"]["source_independence"],"distinct_recorded_origins")
        self.assertEqual(confirmed["conflict"]["comparison"],{"predicate":"same","audience":"overlaps","time":"overlaps","unit":"same"})
        self.assertEqual([r["polarity"] for r in confirmed["report_contexts"]],[True,False])
        self.assertEqual(confirmed["report_contexts"][0]["cohort"],["pilot-guests"])
        self.assertEqual(self.features("read_current_feature",{**scope,"product":"f"*32}),{"state":"unavailable"})
        self.assertEqual(self.features("read_current_feature",{**scope,"receipt":"f"*32}),{"state":"unknown"})
        self.assertEqual(sealed,{p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")})
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Report.md",b"Revised report.\n",prior_reference=self.refs[3])
        self.assertEqual(self.features("read_current_feature",scope),{"state":"needs_review"})

    def test_current_conflict_derived_origin_not_independent_and_damaged_lineage_unknown(self):
        from engine.python.ordinary_evidence_lineage import action
        record=self.confirm(self.preview())
        scope={"product":self.product,"feature":record["feature"],"receipt":record["receipt"]}
        binding={k:self.saved[k] for k in ("product","draft","revision","receipt")}
        binding["case_id"]=self.cases[0]
        options=action(self.root,"list_evidence_lineage",{"product":self.product},approval_owner=self.owner)
        source={x["reference"]:{k:x[k] for k in ("reference","source_id","content_sha")} for x in options["sources"]}
        original,derived=(source[ref] for ref in self.refs[3:])
        for item,relation,parent in ((original,"independent",None),(derived,"derivation",original)):
            out=action(self.root,"record_evidence_lineage",{"binding":binding,"source":item,"relation":relation,"parent":parent},approval_owner=self.owner)
            self.assertEqual(out["state"],"lineage")
        self.assertEqual(self.features("read_current_feature",scope)["conflict"]["source_independence"],"shared")
        # Corrupt the provenance pin only, never the retained report. This
        # must not silently convert an unverifiable origin into independence.
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            db.execute("UPDATE local_lineage_pins SET digest=? WHERE product=? AND reference=?",("0"*64,self.product,original["reference"]))
            db.commit()
        damaged=self.features("read_current_feature",scope)
        self.assertEqual(damaged["conflict"]["source_independence"],"unknown")
        self.assertEqual(damaged["state"],"feature")

    def test_general_exception_conflict_keep_exact_originals_separate_and_restart(self):
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        self.assertEqual(self.read({"feature":"f"*32,"receipt":"e"*32}),{"state":"unknown"})
        preview=self.preview()
        self.assertEqual(preview["state"],"review_required")
        self.assertEqual(preview["selection"]["comparison"]["state"],"open_question")
        self.assertEqual(preview["selection"]["comparison"]["source_independence"],"unknown")
        self.assertFalse(preview["selection"]["comparison"]["policy_changed"])
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.confirm(preview,choice="approve_selected"),{"state":"unavailable"})
        self.assertEqual(self.confirm(preview,review_digest="f"*64),{"state":"review_again"})
        self.assertFalse(self.journal.exists())
        record=self.confirm(preview)
        self.assertEqual(record["state"],"recorded")
        self.assertEqual(self.confirm(preview),record)
        self.assertEqual(self.confirm(preview,attempt="2"*32)["state"],"already_recorded")
        self.assertEqual(self.read(record,recorded_at="2026-12-22T12:59:59Z"),{"state":"unknown"})
        view=self.read(record)
        self.assertEqual(view["state"],"feature")
        self.assertEqual(view["view"]["baseline"]["feature"],record["feature"])
        self.assertIsNone(view["view"]["promise"])
        behaviors=[row for row in view["view"]["rows"] if row["kind"]=="behavior"]
        self.assertEqual([row["statement"] for row in behaviors],["Guests may comment","Enterprise approval is required"])
        self.assertEqual([row["revision"] for row in behaviors],self.receipts[:2])
        self.assertIn("Scoped exception",behaviors[1]["cohort"])
        self.assertEqual([row["statement"] for row in view["view"]["rows"] if row["kind"]=="protection"],["Existing editor stays."])
        reports=[row for row in view["view"]["rows"] if row["kind"]=="report"]
        self.assertEqual([row["evidence"][0] for row in reports],self.refs[3:])
        self.assertNotEqual(reports[0]["id"],reports[1]["id"])
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            evidence=EvidenceStore(db)
            for locator,raw in zip(view["report_locators"],self.raws[3:]):
                self.assertEqual(evidence.passage(self.product,locator["reference"],1,1)["raw"],raw)
        fresh=FeatureOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        self.assertEqual(fresh("recover_feature_receipt",{"product":self.product,"attempt":"1"*32}),record)
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3") if p!=self.journal},before)
        self.assertEqual(self.journal.stat().st_mode&0o777,0o600)

    def test_authenticated_owner_frame_only_and_legacy_recovery_denial(self):
        import socket
        from engine.python.workspace_ipc import Identity, LocalPeerError, serve_hello, _base, _send_frame, _read_frame
        from engine.python.legacy_archive import inspect_backup
        import os
        identity=Identity("1:1","a"*32,os.getpid())
        key="b"*32
        record=[]
        def dispatch(operation,data):
            record.append(operation)
            return self.features(operation,data)
        class SocketPair:
            def __init__(self,peer):self.peer=peer
            def accept(self):return self.peer,None
        frame={**_base(identity),"operation":"list_features","nonce":"d"*32,"value":{"product":self.product}}
        for credentials in ({},{"key":"c"*32},{"key":key}):
            client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
            with client,server:
                _send_frame(client,{**frame,**credentials},limit=274432)
                if credentials.get("key")!=key:
                    with self.assertRaises(LocalPeerError):
                        serve_hello(SocketPair(server),identity,desktop_key=key,draft_action=dispatch)
                else:
                    serve_hello(SocketPair(server),identity,desktop_key=key,draft_action=dispatch)
                    self.assertEqual(_read_frame(client,274432)["value"]["state"],"feature_catalog")
        self.assertEqual(record,["list_features"])
        self.assertFalse(self.journal.exists())
        self.confirm(self.preview())
        snapshot=self.journal.read_bytes()
        with self.assertRaises(ValueError):inspect_backup(self.journal)
        self.assertEqual(self.journal.read_bytes(),snapshot)

    def test_ordinary_baseline_digest_binds_structured_metadata_and_diff_stays_unknown(self):
        from engine.python.local_product_diff import read_local_product_diff
        case=self.cases[0]
        data={"product":self.product,"case_id":case,"draft":self.saved["draft"],
              "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
              "locators":[{"reference":self.refs[0],"start_line":None,"end_line":None}],
              "metadata":{"conditions":[{"role":"guest","region":"eu"}],"outcome":"Guests may comment",
              "protections":{"state":"recorded","items":["Existing editor stays."]},"exclusions":{"state":"none","items":[]},
              "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-22T09:00:00Z","effective_end":{"state":"open"}}}
        preview=self.owner("prepare_baseline",data)
        self.assertEqual(preview["state"],"review_required")
        self.assertEqual(preview["selection"]["basis"]["draft_case"]["condition"],"Guest")
        mismatch={**data,"metadata":{**data["metadata"],"conditions":[{"role":"guest","region":"us"}]}}
        old=(self.root/"local-approvals-v1.sqlite3").read_bytes()
        self.assertEqual(self.owner("approve_baseline",{**mismatch,"attempt":"9"*32,"choice":"approve_selected",
                         "review_digest":preview["review_digest"]}),{"state":"review_again"})
        self.assertEqual((self.root/"local-approvals-v1.sqlite3").read_bytes(),old)
        unknown={**data,"metadata":{**data["metadata"],"conditions":[{"role":"guest","unsupported":"x"}]}}
        self.assertEqual(self.owner("prepare_baseline",unknown),{"state":"unavailable"})
        diff=read_local_product_diff(self.root,self.owner,{"product":self.product,"case_id":case,"draft":self.saved["draft"],
            "revision":self.saved["revision"],"receipt":self.saved["receipt"]})
        self.assertEqual(diff["outcomes"][0]["status"],"unknown")
        self.assertEqual(diff["outcomes"][0]["reason"],"conditions_not_exactly_comparable")

    def test_membership_without_observations_preserves_reviewed_scope_and_no_substitute(self):
        self.request={**self.request,"reports":[]}
        original={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        preview=self.preview()
        self.assertEqual(preview["state"],"review_required")
        self.assertEqual(preview["selection"]["comparison"],{"state":"no_reports","policy_changed":False})
        self.assertFalse(self.journal.exists())
        record=self.confirm(preview)
        self.assertEqual(record["state"],"recorded")
        self.assertEqual(self.confirm(preview),record)
        scope={"product":self.product,"feature":record["feature"],"receipt":record["receipt"]}
        cold=FeatureOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        sealed=self.journal.read_bytes()
        view=cold("read_current_feature",scope)
        self.assertEqual(view["conflict"],{"state":"no_reports","policy_changed":False})
        self.assertEqual(view["report_locators"],[])
        self.assertEqual(view["report_contexts"],[])
        self.assertEqual([row["statement"] for row in view["view"]["rows"] if row["kind"]=="behavior"],
                         ["Guests may comment","Enterprise approval is required"])
        self.assertEqual([row["statement"] for row in view["view"]["rows"] if row["kind"]=="protection"],["Existing editor stays."])
        self.assertNotIn(self.refs[3],str(view))
        self.assertNotIn(self.refs[4],str(view))
        self.assertEqual(cold("read_current_feature",{**scope,"product":"f"*32}),{"state":"unavailable"})
        self.assertEqual(cold("read_current_feature",{**scope,"receipt":"f"*32}),{"state":"unknown"})
        self.assertEqual(self.journal.read_bytes(),sealed)
        self.assertTrue(all((self.root/name).read_bytes()==raw for name,raw in original.items()))
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"General.md",b"Changed policy.\n",prior_reference=self.refs[0])
        self.assertEqual(cold("read_current_feature",scope),{"state":"needs_review"})

    def test_catalog_current_read_and_unknown_schema_fail_closed(self):
        initial=self.features("list_features",{"product":self.product})
        self.assertEqual(initial["state"],"feature_catalog")
        self.assertEqual(len(initial["cases"]),3)
        self.assertEqual(len(initial["sources"]),5)
        self.assertEqual(initial["features"],[])
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.features("list_features",{"product":"f"*32}),{"state":"unavailable"})
        record=self.confirm(self.preview())
        current={"product":self.product,"feature":record["feature"],"receipt":record["receipt"]}
        self.assertEqual(self.features("read_current_feature",current)["state"],"feature")
        self.assertEqual(self.features("list_features",{"product":self.product})["features"],
                         [{"feature":record["feature"],"receipt":record["receipt"],"title":"Guest commenting"}])
        before=self.journal.read_bytes()
        self.assertEqual(self.features("read_current_feature",{**current,"receipt":"f"*32}),{"state":"unknown"})
        self.assertEqual(self.journal.read_bytes(),before)
        with closing(sqlite3.connect(self.journal)) as db:
            db.execute("PRAGMA user_version=2");db.commit()
        incompatible=self.journal.read_bytes()
        self.assertEqual(self.features("list_features",{"product":self.product}),{"state":"unavailable"})
        self.assertEqual(self.features("read_current_feature",current),{"state":"unavailable"})
        self.assertEqual(self.features("approve_feature",{**self.request,"choice":"approve_feature_membership",
                             "attempt":"2"*32,"review_digest":"0"*64}),{"state":"unavailable"})
        self.assertEqual(self.journal.read_bytes(),incompatible)

    def test_fail_closed_wrong_scope_equal_polarity_and_stale_session(self):
        a,b=self.request["reports"]
        for altered in (
            {"exception":self.request["general"]},
            {"exception":{"case_id":self.cases[2],"baseline_receipt":self.receipts[2]}},
            {"reports":[a,{**b,"polarity":True}]},
            {"reports":[a,{**b,"cohort":["other"]}]},
            {"reports":[a,{**b,"citation":a["citation"]}]},
            {"reports":[a,{**b,"unit":"count"}]},
            {"reports":[a,{**b,"end":"2026-12-22T14:00:00Z"}]},
            {"principal":"owner"},
        ):
            with self.subTest(altered=altered):
                self.assertEqual(self.features("prepare_feature",{**self.request,**altered}),{"state":"unavailable"})
                self.assertFalse(self.journal.exists())
        preview=self.preview()
        new=FeatureOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        self.assertEqual(new("approve_feature",{**self.request,"choice":"approve_feature_membership",
                         "attempt":"2"*32,"review_digest":preview["review_digest"]}),{"state":"review_again"})
        self.assertFalse(self.journal.exists())

    def test_corrected_report_block_and_immutable_receipt(self):
        record=self.confirm(self.preview())
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Report.md",b"Updated conflicting report.\n",prior_reference=self.refs[3])
        self.assertEqual(self.read(record),{"state":"needs_review"})
        self.assertEqual(self.features("recover_feature_receipt",{"product":self.product,"attempt":"1"*32}),record)
        self.assertEqual(self.confirm({"review_digest":"0"*64}),{"state":"unavailable"})

    def test_transactional_first_admission_rollback(self):
        preview=self.preview()
        with patch.object(self.features,"_prepare",side_effect=[preview,{**preview,"review_digest":"0"*64}]):
            self.assertEqual(self.confirm(preview),{"state":"unavailable"})
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.confirm(preview)["state"],"recorded")

    def test_new_general_revision_is_not_silently_replaced_by_association(self):
        record=self.confirm(self.preview())
        general_case=self.cases[0]
        self.now=datetime(2026,12,22,14,tzinfo=timezone.utc)
        request={"product":self.product,"case_id":general_case,"draft":self.saved["draft"],
                 "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
                 "locators":[{"reference":self.refs[0],"start_line":None,"end_line":None}],
                 "metadata":{"conditions":[{"role":"guest"}],"outcome":"Guests may comment",
                             "protections":{"state":"recorded","items":["New explicit control."]},
                             "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                             "effective_from":"2026-12-22T13:30:00Z","effective_end":{"state":"open"}}}
        review=self.owner("prepare_baseline",request)
        self.assertEqual(review["state"],"review_required")
        new=self.owner("approve_baseline",{**request,"choice":"approve_selected","review_digest":review["review_digest"],"attempt":"f"*32})
        self.assertEqual(new["state"],"recorded")
        self.assertEqual(self.read(record,recorded_at="2026-12-22T14:00:00Z",effective_at="2026-12-22T14:00:00Z"),
                         {"state":"needs_review"})
        historical=self.read(record)
        self.assertEqual(historical["state"],"feature")
        self.assertEqual(historical["receipt"],record["receipt"])
        self.assertEqual(self.owner("read_baseline",{"product":self.product,"case_id":general_case,
                         "recorded_at":"2026-12-22T14:00:00Z","effective_at":"2026-12-22T14:00:00Z"})["receipt"],new["receipt"])
