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
from engine.python.relationship_owner import RelationshipOwner


class RelationshipAdmissionTest(TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.now=datetime(2026,12,22,12,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="a"*32,clock=lambda:self.now)
        self.relations=RelationshipOwner(self.owner)
        self.cases=["c"*32,"d"*32,"e"*32]
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            empty=drafts.initial()
            body=empty["body"]
            body["cases"]=[{"id":case,"name":name,"condition":condition,"outcome":outcome}
                           for case,name,condition,outcome in zip(self.cases,
                           ("Guest commenting","Seat billing","Unrelated account"),
                           ("New guest invitation","New guest invitation","Existing paid editor"),
                           ("Comment is persisted","Seat count is unchanged","Existing editor stays"))]
            body["active_case"]=self.cases[0]
            self.saved=drafts.save(empty["product"],empty["draft"],0,body)
        self.product=self.saved["product"]
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            store=EvidenceStore(db)
            self.refs=[store.ingest(self.product,caption,raw) for caption,raw in (
                ("Comment.md",b"Comment persisted.\r\n"),("Billing.md",b"No paid seat increase.\n"),
                ("Editor.md",b"Earlier editor remains.\n"),("Relationship.md",b"Guest commenting requires the no-seat billing rule.\r\n"))]
        self.receipts=[]
        for index,case in enumerate(body["cases"]):
            request={"product":self.product,"case_id":case["id"],"draft":self.saved["draft"],
                     "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
                     "locators":[{"reference":self.refs[index],"start_line":None,"end_line":None}],
                     "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                      "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
                      "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-22T10:00:00Z",
                      "effective_end":{"state":"open"}}}
            prepared=self.owner("prepare_baseline",request)
            self.assertEqual(prepared["state"],"review_required")
            result=self.owner("approve_baseline",{**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":str(index+1)*32})
            self.assertEqual(result["state"],"recorded")
            self.receipts.append(result["receipt"])
        self.request={"product":self.product,"source":{"case_id":self.cases[0],"baseline_receipt":self.receipts[0]},
                      "target":{"case_id":self.cases[1],"baseline_receipt":self.receipts[1]},
                      "kind":"DEPENDS_ON","wording":"Guest commenting depends on no paid seat increase.",
                      "citation":{"reference":self.refs[3],"start_line":None,"end_line":None},
                      "effective_from":"2026-12-22T11:00:00Z","effective_end":{"state":"open"}}
        self.journal=self.root/"local-relationships-v1.sqlite3"

    def preview(self):
        return self.relations("prepare_relationship",self.request)

    def confirm(self,preview,**overrides):
        return self.relations("approve_relationship",{**self.request,"choice":"approve_dependency",
                              "attempt":"1"*32,"review_digest":preview["review_digest"],**overrides})

    def read(self,recorded,**overrides):
        return self.relations("read_relationship",{"product":self.product,"receipt":recorded["receipt"],
                              "recorded_at":"2026-12-22T12:00:00Z","effective_at":"2026-12-22T12:00:00Z",**overrides})

    def test_authenticated_graph_frame_only_and_unknown_journal_recovery_denial(self):
        import os,socket
        from engine.python.workspace_ipc import Identity,LocalPeerError,serve_hello,_base,_send_frame,_read_frame
        from engine.python.legacy_archive import inspect_backup
        key="b"*32;identity=Identity("1:1","a"*32,os.getpid());calls=[]
        class Pair:
            def __init__(self,peer):self.peer=peer
            def accept(self):return self.peer,None
        def dispatch(operation,body):
            calls.append(operation)
            return self.relations(operation,body)
        root={"product":self.product,"case_id":self.cases[0],"baseline_receipt":self.receipts[0]}
        frame={**_base(identity),"operation":"prepare_relationship_view","nonce":"d"*32,"value":root}
        for credentials in ({},{"key":"c"*32},{"key":key}):
            client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
            with client,server:
                _send_frame(client,{**frame,**credentials},limit=274432)
                if credentials.get("key")!=key:
                    with self.assertRaises(LocalPeerError):serve_hello(Pair(server),identity,desktop_key=key,draft_action=dispatch)
                else:
                    serve_hello(Pair(server),identity,desktop_key=key,draft_action=dispatch)
                    self.assertEqual(_read_frame(client,274432)["value"]["state"],"relationship_view")
        self.assertEqual(calls,["prepare_relationship_view"])
        self.assertFalse(self.journal.exists())
        receipt=self.confirm(self.preview())
        self.assertEqual(receipt["state"],"recorded")
        before=self.journal.read_bytes()
        with self.assertRaises(ValueError):inspect_backup(self.journal)
        self.assertEqual(self.journal.read_bytes(),before)
        with closing(sqlite3.connect(self.journal)) as db:
            db.execute("CREATE TABLE unsupported_history (value TEXT)");db.commit()
        unknown=self.journal.read_bytes()
        self.assertEqual(self.relations("prepare_relationship_view",root),{"state":"unavailable"})
        self.assertEqual(self.read(receipt),{"state":"unavailable"})
        self.assertEqual(self.journal.read_bytes(),unknown)

    def test_actual_high_degree_graph_cycle_bounded_pages_citation_and_stale_denial(self):
        # All additional records and links are independently approved through
        # ordinary owner contracts, not fixture relationships or graph seeding.
        from engine.python.draft_api import action as draft
        from engine.python.evidence_api import action as evidence
        from base64 import b64encode
        from uuid import uuid4
        current=draft(self.root,"read_draft",None)["record"]
        body=current["body"]
        peers=[{"id":uuid4().hex,"name":f"Dependency {i+1:02}","condition":"New guest invitation",
                "outcome":f"Outcome {i+1:02}"} for i in range(12)]
        updated=draft(self.root,"save_draft",{"revision":current["revision"],"body":{**body,"cases":[*body["cases"],*peers]}})
        self.assertEqual(updated["state"],"saved")
        current=draft(self.root,"read_draft",None)["record"]
        hub=body["cases"][0]
        endpoints=[]
        for peer in peers:
            req={"product":self.product,"case_id":peer["id"],"draft":current["draft"],
                 "draft_revision":current["revision"],"draft_receipt":current["receipt"],
                 "locators":[{"reference":self.refs[0],"start_line":None,"end_line":None}],
                 "metadata":{"conditions":[{"condition":"New guest invitation"}],"outcome":peer["outcome"],
                 "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                 "effective_from":"2026-12-22T10:00:00Z","effective_end":{"state":"open"}}}
            prepared=self.owner("prepare_baseline",req)
            result=self.owner("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            self.assertEqual(result["state"],"recorded")
            endpoints.append({"case_id":peer["id"],"baseline_receipt":result["receipt"]})
        lines=[f"{hub['name']} depends on {peer['name']}."+chr(13)+chr(10) for peer in peers]+[f"{peers[0]['name']} depends on {hub['name']}."+chr(10)]
        source=evidence(self.root,"add_evidence",{"caption":"Reviewed dependencies.md","bytes":b64encode("".join(lines).encode()).decode(),"replaces":None})
        self.assertEqual(source["state"],"added")
        root_endpoint={"case_id":hub["id"],"baseline_receipt":self.receipts[0]}
        edges=[]
        before={file.name:file.read_bytes() for file in self.root.glob("*.sqlite3")}
        for i,line in enumerate(lines):
            a,b=(root_endpoint,endpoints[i]) if i<len(peers) else (endpoints[0],root_endpoint)
            req={**self.request,"source":a,"target":b,"wording":line.strip(),
                 "citation":{"reference":source["reference"],"start_line":i+1,"end_line":i+1}}
            review=self.relations("prepare_relationship",req)
            receipt=self.relations("approve_relationship",{**req,"choice":"approve_dependency","attempt":uuid4().hex,"review_digest":review["review_digest"]})
            self.assertEqual(receipt["state"],"recorded");edges.append(receipt["receipt"])
        self.assertEqual({name:(self.root/name).read_bytes() for name in before},before)
        view=self.relations("prepare_relationship_view",{"product":self.product,**root_endpoint})
        self.assertEqual(view["state"],"relationship_view")
        data={"scope":view["scope"],"root":view["root"],"cursor":None,"limit":4}
        pages=[self.relations("read_relationship_page",data)]
        for _ in range(2):
            pages.append(self.relations("read_relationship_page",{**data,"cursor":pages[-1]["next"]}))
        self.assertEqual([len(page["paths"]) for page in pages],[4,4,4])
        self.assertTrue(all(page["incomplete"] for page in pages))
        self.assertEqual([page["omitted"] for page in pages],[9,5,1])
        all_paths=[path for page in pages for path in page["paths"]]
        self.assertEqual(len({path["hops"][0]["id"] for path in all_paths}),12)
        tail=self.relations("read_relationship_page",{**data,"cursor":pages[-1]["next"]})
        self.assertFalse(tail["incomplete"]);self.assertNotIn("next",tail)
        joined=all_paths+tail["paths"]
        self.assertEqual(len(joined),13)
        self.assertEqual({path["direction"] for path in joined},{"incoming","outgoing"})
        self.assertEqual(len({n["id"] for page in [*pages,tail] for n in page["nodes"]}),13)
        for path in joined:
            edge=path["hops"][0]
            pin=self.relations("read_relationship_citation",{"scope":view["scope"],"root":view["root"],"receipt":edge["id"]})
            self.assertEqual(pin["state"],"relationship_citation")
            self.assertEqual(pin["proof"]["reference"],source["reference"])
            self.assertEqual(len(pin["proof"]["digest"]),64)
        self.assertEqual(self.relations("read_relationship_page",{**data,"cursor":"4."+"a"*64}),{"state":"unavailable"})
        self.assertEqual(self.relations("read_relationship_page",{**data,"scope":{**view["scope"],"product":"f"*32}}),{"state":"unavailable"})
        snapshot=self.journal.read_bytes()
        replacement=evidence(self.root,"add_evidence",{"caption":"Revised relationships.md","bytes":b64encode(b"Reconsider policy.").decode(),"replaces":source["reference"]})
        self.assertEqual(replacement["state"],"added")
        self.assertEqual(self.relations("read_relationship_page",{**data,"cursor":pages[0]["next"]}),{"state":"unavailable"})
        latest=self.relations("prepare_relationship_view",{"product":self.product,**root_endpoint})
        empty=self.relations("read_relationship_page",{"scope":latest["scope"],"root":latest["root"],"cursor":None,"limit":4})
        self.assertTrue(empty["incomplete"]);self.assertEqual(empty["omitted"],13);self.assertEqual(empty["paths"],[])
        self.assertEqual(self.journal.read_bytes(),snapshot)

    def test_explicit_review_scoped_temporal_receipt_and_restart_no_approval_change(self):
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        self.assertEqual(self.read({"receipt":"f"*32}),{"state":"unknown"})
        preview=self.preview()
        self.assertEqual(preview["state"],"review_required")
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.confirm(preview,choice="approve_selected"),{"state":"unavailable"})
        self.assertEqual(self.confirm(preview,review_digest="f"*64),{"state":"review_again"})
        self.assertFalse(self.journal.exists())
        result=self.confirm(preview)
        self.assertEqual(result["state"],"recorded")
        self.assertEqual(result["selection"]["source"]["case_id"],self.cases[0])
        self.assertEqual(result["selection"]["target"]["case_id"],self.cases[1])
        self.assertEqual(result["selection"]["proof"]["reference"],self.refs[3])
        self.assertEqual(self.confirm(preview),result)
        self.assertEqual(self.confirm(preview,attempt="2"*32)["state"],"already_recorded")
        self.assertEqual(self.read(result,recorded_at="2026-12-22T11:59:59Z"),{"state":"unknown"})
        self.assertEqual(self.read(result,effective_at="2026-12-22T10:59:59Z"),{"state":"unknown"})
        self.assertEqual(self.read(result)["state"],"applicable")
        fresh=RelationshipOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        self.assertEqual(fresh("recover_relationship_receipt",{"product":self.product,"attempt":"1"*32}),result)
        self.assertEqual(self.read(result,product="f"*32),{"state":"unavailable"})
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3") if p!=self.journal},before)
        self.assertEqual(self.journal.stat().st_mode&0o777,0o600)
        with closing(sqlite3.connect(self.journal)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM relationship_admissions").fetchone()[0],1)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_reject_incompatible_missing_stale_and_forged(self):
        for altered in (
            {"target":self.request["source"]},
            {"target":{"case_id":self.cases[1],"baseline_receipt":"f"*32}},
            {"target":{"case_id":self.cases[2],"baseline_receipt":self.receipts[2]}},
            {"kind":"RELATED_TO"},
            {"citation":{"reference":"f"*32+"#text","start_line":None,"end_line":None}},
            {"citation":{"reference":self.refs[3],"start_line":5,"end_line":5}},
            {"effective_end":{"state":"unknown"}},
            {"effective_from":"2026-12-22T09:00:00Z"},
            {"principal":"owner"},
        ):
            with self.subTest(altered=altered):
                answer=self.relations("prepare_relationship",{**self.request,**altered})
                self.assertEqual(answer,{"state":"unavailable"})
                self.assertFalse(self.journal.exists())
        preview=self.preview()
        new=RelationshipOwner(ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.now))
        self.assertEqual(new("approve_relationship",{**self.request,"choice":"approve_dependency",
                         "attempt":"2"*32,"review_digest":preview["review_digest"]}),{"state":"review_again"})
        self.assertFalse(self.journal.exists())
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Relationship.md",b"Changed relationship.\n",prior_reference=self.refs[3])
        self.assertEqual(self.confirm(preview),{"state":"unavailable"})
        self.assertFalse(self.journal.exists())

    def test_correction_blocks_applicability_but_history_remains(self):
        result=self.confirm(self.preview())
        self.assertEqual(result["state"],"recorded")
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Relationship.md",b"Changed relationship.\n",prior_reference=self.refs[3])
        self.assertEqual(self.read(result),{"state":"needs_review"})
        self.assertEqual(self.relations("recover_relationship_receipt",{"product":self.product,"attempt":"1"*32}),result)
        self.assertEqual(self.relations("approve_relationship",{**self.request,"choice":"approve_dependency",
                         "attempt":"1"*32,"review_digest":"0"*64}),{"state":"unavailable"})

    def test_directed_reverse_explicit_and_transaction_rollback(self):
        original=self.confirm(self.preview())
        self.assertEqual(original["state"],"recorded")
        self.assertEqual(self.relations("prepare_relationship",{**self.request,"wording":"Different wording"}),{"state":"unavailable"})
        reverse={**self.request,"source":self.request["target"],"target":self.request["source"],
                 "wording":"Billing rule depends on the recorded guest behavior."}
        preview=self.relations("prepare_relationship",reverse)
        self.assertEqual(preview["state"],"review_required")
        payload={**reverse,"choice":"approve_dependency","attempt":"2"*32,"review_digest":preview["review_digest"]}
        # Revalidation inside the admission transaction detects a stale review.
        with patch.object(self.relations,"_prepare",side_effect=[preview,{**preview,"review_digest":"0"*64}]):
            self.assertEqual(self.relations("approve_relationship",payload),{"state":"unavailable"})
        with closing(sqlite3.connect(self.journal)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM relationship_admissions").fetchone()[0],1)
        recorded=self.relations("approve_relationship",payload)
        self.assertEqual(recorded["state"],"recorded")
        self.assertNotEqual(recorded["receipt"],original["receipt"])
        self.assertEqual(recorded["selection"]["source"]["case_id"],self.cases[1])
        self.assertEqual(recorded["selection"]["target"]["case_id"],self.cases[0])
        with closing(sqlite3.connect(self.journal)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM relationship_admissions").fetchone()[0],2)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_superseded_endpoint_blocks_current_read_and_old_review(self):
        recorded=self.confirm(self.preview())
        self.assertEqual(recorded["state"],"recorded")
        reverse={**self.request,"source":self.request["target"],"target":self.request["source"],
                 "wording":"Reverse explicitly reviewed dependency."}
        reverse_preview=self.relations("prepare_relationship",reverse)
        self.assertEqual(reverse_preview["state"],"review_required")
        self.now=datetime(2026,12,22,13,tzinfo=timezone.utc)
        case=self.cases[0]
        replacement={"product":self.product,"case_id":case,"draft":self.saved["draft"],
                     "draft_revision":self.saved["revision"],"draft_receipt":self.saved["receipt"],
                     "locators":[{"reference":self.refs[0],"start_line":None,"end_line":None}],
                     "metadata":{"conditions":[{"condition":"A guest is invited"}],
                         "outcome":"Comment is persisted","protections":{"state":"recorded","items":["New explicit safeguard."]},
                         "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                         "effective_from":"2026-12-22T12:30:00Z","effective_end":{"state":"open"}}}
        prepared=self.owner("prepare_baseline",replacement)
        self.assertEqual(prepared["state"],"review_required")
        self.assertEqual(self.owner("approve_baseline",{**replacement,"choice":"approve_selected",
                     "attempt":"f"*32,"review_digest":prepared["review_digest"]})["state"],"recorded")
        self.assertEqual(self.read(recorded,recorded_at="2026-12-22T13:00:00Z",effective_at="2026-12-22T13:00:00Z"),
                         {"state":"needs_review"})
        self.assertEqual(self.read(recorded)["state"],"applicable")
        self.assertEqual(self.relations("approve_relationship",{**reverse,"choice":"approve_dependency",
                         "attempt":"2"*32,"review_digest":reverse_preview["review_digest"]}),{"state":"unavailable"})

    def test_failed_initial_admission_removes_only_its_empty_rollback_journal(self):
        preview=self.preview()
        with patch.object(self.relations,"_prepare",side_effect=[preview,{**preview,"review_digest":"0"*64}]):
            self.assertEqual(self.confirm(preview),{"state":"unavailable"})
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.confirm(preview)["state"],"recorded")

    def test_product_impact_holds_unaffected_and_rechecks_exact_reviewed_sources(self):
        from engine.python.draft_api import action as draft
        from engine.python.local_product_impact import action
        record=self.confirm(self.preview())
        self.assertEqual(record["state"],"recorded")
        latest=draft(self.root,"read_draft",None)["record"]
        body=latest["body"]
        body["cases"][0]["outcome"]="Comment and reaction are saved."
        draft(self.root,"save_draft",{"revision":latest["revision"],"body":body})
        proposal=draft(self.root,"read_draft",None)["record"]
        request={**{k:proposal[k] for k in ("product","draft","revision","receipt")},
                 "case_id":self.cases[0],"baseline_receipt":self.receipts[0]}
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        impact=action(self.owner,request)
        self.assertEqual(impact["state"],"product_impact_basis")
        self.assertEqual(impact["proposal"]["status"],"outcome_changed")
        self.assertEqual(impact["unaffected"],"not_established")
        self.assertEqual([(v["receipt"],v["case_id"],v["direction"],v["source"]["reference"]) for v in impact["direct_links"]],
                         [(record["receipt"],self.cases[1],"outgoing",self.refs[3])])
        self.assertEqual(impact["baseline_sources"][0]["reference"],self.refs[0])
        self.assertEqual(action(self.owner,{**request,"baseline_receipt":self.receipts[1]}),{"state":"unavailable"})
        self.assertEqual(action(self.owner,{**request,"product":"f"*32}),{"state":"unavailable"})
        self.assertEqual(action(self.owner,{**request,"receipt":latest["receipt"]}),{"state":"unavailable"})
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")},before)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Relationship.md",b"Relationship needs review.\r\n",self.refs[3])
        partial=action(self.owner,request)
        self.assertEqual(partial["direct_links"],[])
        self.assertEqual(partial["link_coverage"],"bounded_partial")
        self.assertEqual(partial["unaffected"],"not_established")
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Comment.md",b"Approved condition needs review.\r\n",self.refs[0])
        self.assertEqual(action(self.owner,request),{"state":"unavailable"})
