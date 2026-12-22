from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import sqlite3

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_correction_deferral import action as defer
from engine.python.local_correction_route import action
from engine.python.workspace_lock import own_workspace


class CorrectionRouteTests(TestCase):
    def test_exact_two_citations_only_reawaken_without_policy_mutation(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            def owner(fd,session):
                i=root.stat()
                return ApprovalOwner(f"/proc/self/fd/{fd}",workspace_identity=f"{i.st_dev:x}:{i.st_ino:x}",session=session,
                       clock=lambda:datetime(2026,12,21,10,tzinfo=timezone.utc))
            with own_workspace(root) as fd:
                a,b,c=("a"*32,"b"*32,"c"*32)
                with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                    initial=drafts.initial();body=initial["body"]
                    body["cases"]=[{"id":key,"name":name,"condition":name,"outcome":outcome}
                                   for key,name,outcome in ((a,"Next guest","No new seat"),(b,"Earlier guest","Needs separate review"),
                                                            (c,"Paid editor","Editor access stays"))]
                    body["active_case"]=a
                    saved=drafts.save(initial["product"],initial["draft"],0,body)
                product=saved["product"]
                db_path=root/"evidence-v1.sqlite3"
                with closing(sqlite3.connect(db_path)) as db:
                    store=EvidenceStore(db)
                    source=store.ingest(product,"Invitations",b"Guest case.\r\nEarlier case.\r\n")
                    unrelated=store.ingest(product,"Editors",b"Editors stay.\r\n")
                live=owner(fd,"1"*32)
                receipts=[]
                for index in range(3):
                    case=body["cases"][index];ref=source if index<2 else unrelated
                    selected_line=index+1 if index<2 else 1
                    req={"product":product,"case_id":case["id"],"draft":saved["draft"],"draft_revision":saved["revision"],
                         "draft_receipt":saved["receipt"],"locators":[{"reference":ref,"start_line":selected_line,"end_line":selected_line}],
                         "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                          "protections":{"state":"recorded","items":["Paid editor access stays."]},
                          "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                          "effective_from":"2026-12-20T10:00:00Z","effective_end":{"state":"open"}}}
                    prepared=live("prepare_baseline",req)
                    self.assertEqual(prepared["state"],"review_required")
                    result=live("approve_baseline",{**req,"choice":"approve_selected","attempt":str(index+1)*32,
                                                   "review_digest":prepared["review_digest"]})
                    self.assertEqual(result["state"],"recorded")
                    receipts.append(result)
                query={**{k:saved[k] for k in ("product","draft","revision","receipt")},"case_id":a}
                self.assertEqual(action(live,query),{"state":"unavailable"})
                with closing(sqlite3.connect(db_path)) as db:
                    new=EvidenceStore(db).ingest(product,"Invitations",b"Next invitation updated.\r\nEarlier condition uncertain.\r\n",source)
                snapshots={name:(root/name).read_bytes() for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3")}
                route=action(live,query)
                self.assertEqual(route["state"],"correction_route")
                self.assertEqual((route["original"]["reference"],route["replacement"]["reference"]),(source,new))
                self.assertEqual(route["original"]["text"],"Guest case.\r\n")
                self.assertEqual(route["replacement"]["text"],"Next invitation updated.\r\nEarlier condition uncertain.\r\n")
                self.assertEqual((route["previous_receipt"],route["approved_recorded_at"]),(receipts[0]["receipt"],receipts[0]["recorded_at"]))
                self.assertEqual(route["related"],[{"id":b,"name":"Earlier guest","prior_receipt":receipts[1]["receipt"],
                                  "approved_recorded_at":receipts[1]["recorded_at"],"original_lines":{"start_line":2,"end_line":2}}])
                self.assertEqual((route["source_revision_dates"],route["materiality"]),("not_recorded","unknown"))
                self.assertEqual(action(live,{**query,"case_id":c}),{"state":"unavailable"})
                self.assertEqual(action(live,{**query,"product":"f"*32}),{"state":"unavailable"})
                self.assertEqual(action(live,{**query,"receipt":"0"*32}),{"state":"unavailable"})
                secondary=action(live,{**query,"case_id":b})
                self.assertFalse(secondary["current_draft_case"]);self.assertIsNone(secondary["deferral"])
                self.assertFalse((root/"correction-attention-v1.sqlite3").exists())
                pin=route["deferral"]
                command={"choice":"defer","event":pin["event"],"pin":pin["pin"],"attempt":"f"*32,"until":None}
                self.assertEqual(defer(live,"defer_current_correction",command)["state"],"recorded")
                self.assertEqual({name:(root/name).read_bytes() for name in snapshots},snapshots)
            with own_workspace(root) as fd:
                fresh=owner(fd,"2"*32)
                self.assertTrue(action(fresh,query)["deferral"]["deferred"])
                self.assertEqual(defer(fresh,"defer_current_correction",command)["state"],"recorded")
                self.assertEqual(defer(fresh,"defer_current_correction",{**command,"attempt":"d"*32}),{"state":"review_again"})
                with closing(sqlite3.connect(db_path)) as db:
                    next_ref=EvidenceStore(db).ingest(product,"Invitations",b"Newer unreviewed correction.\r\n",new)
                latest=action(fresh,query)
                self.assertEqual(latest["replacement"]["reference"],next_ref)
                self.assertFalse(latest["deferral"]["deferred"])
                self.assertIn("earlier_deferral",latest["deferral"])
                self.assertEqual(defer(fresh,"defer_current_correction",command),{"state":"review_again"})
                self.assertEqual(fresh("read_baseline",{"product":product,"case_id":a,"recorded_at":"2026-12-21T10:00:00Z","effective_at":"2026-12-21T10:00:00Z"}),{"state":"needs_review"})
                self.assertEqual((root/"local-approvals-v1.sqlite3").read_bytes(),snapshots["local-approvals-v1.sqlite3"])
