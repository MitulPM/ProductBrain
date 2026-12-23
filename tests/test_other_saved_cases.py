from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_product_diff import read_other_saved_cases


class OtherSavedCases(TestCase):
    def test_two_approved_scoped_cases_and_unknown_third(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            a,b,c="a"*32,"b"*32,"c"*32
            body={"title":"Invitations","active_case":a,"cases":[
                {"id":a,"name":"Guest","condition":"Guest invited","outcome":"Comments"},
                {"id":b,"name":"Editor","condition":"Paid editor","outcome":"Retain access"},
                {"id":c,"name":"Earlier invitation","condition":"Older invite","outcome":None}]}
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as store:
                initial=store.initial()
                saved=store.save(initial["product"],initial["draft"],0,body)
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                ref=EvidenceStore(db).ingest(saved["product"],"policy.md",b"Guest comments; paid editors retain access.")
            receipts=[]
            for case in body["cases"][:2]:
                request={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],
                         "draft_revision":1,"draft_receipt":saved["receipt"],
                         "locators":[{"reference":ref,"start_line":None,"end_line":None}],
                         "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                                     "protections":{"state":"recorded","items":["Retain access"]},
                                     "exclusions":{"state":"unknown","items":[]},"questions":{"state":"unknown","items":[]},
                                     "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                prepared=owner("prepare_baseline",request)
                self.assertEqual(prepared["state"],"review_required")
                accepted=owner("approve_baseline",{**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":case["id"]})
                self.assertEqual(accepted["state"],"recorded")
                receipts.append(accepted["receipt"])
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as store:
                body["cases"][0]["outcome"]="View only"
                current=store.save(saved["product"],saved["draft"],1,body)
            query={**current,"case_id":a,"baseline_receipt":receipts[0]}
            before={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            result=read_other_saved_cases(root,owner,query)
            self.assertEqual(result["state"],"other_saved_cases")
            self.assertEqual(result["total"],2)
            self.assertEqual(result["rows"][0]["outcome"]["status"],"outcome_unchanged")
            self.assertEqual(result["rows"][0]["protected"]["rows"][0]["status"],"fulfillment_unresolved")
            self.assertEqual(result["rows"][1],{"case_id":c,"name":"Earlier invitation","state":"unknown"})
            for bad in ({"baseline_receipt":receipts[1]},{"receipt":saved["receipt"]},{"product":"0"*32},{"case_id":c}):
                self.assertEqual(read_other_saved_cases(root,owner,{**query,**bad}),{"state":"unavailable"})
            # Fixed semantic fallback is an exact, bounded view of the same
            # independent owner records, not a new affected-customer claim.
            matrix=read_other_saved_cases(root,owner,{**query,"view":"fixed_matrix"})
            self.assertEqual(matrix["state"],"fixed_case_matrix")
            self.assertEqual(matrix["baseline_receipt"],receipts[0])
            self.assertEqual(matrix["total"],3)
            self.assertEqual([item["case_id"] for item in matrix["rows"]],[a,b,c])
            selected,editor,earlier=matrix["rows"]
            self.assertEqual(selected["outcome"]["status"],"outcome_changed")
            self.assertEqual(selected["outcome"]["accepted"]["outcome"],"Comments")
            self.assertEqual(selected["proposal"],{"condition":"Guest invited","outcome":"View only"})
            self.assertEqual(editor["outcome"]["status"],"outcome_unchanged")
            self.assertEqual(editor["approval"]["receipt"],receipts[1])
            self.assertEqual(editor["pins"][0]["reference"],ref)
            self.assertEqual(editor["open_questions"]["coverage"],"unknown")
            self.assertEqual(earlier,{"case_id":c,"name":"Earlier invitation","state":"unknown",
                                      "proposal":{"condition":"Older invite","outcome":None}})
            self.assertNotIn("unaffected",str(matrix))
            for change in ({"view":"unverified_impact"},{"baseline_receipt":receipts[1]},
                           {"receipt":saved["receipt"]},{"product":"0"*32},{"case_id":c}):
                self.assertEqual(read_other_saved_cases(root,owner,{**query,"view":"fixed_matrix",**change}),{"state":"unavailable"})
            self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(saved["product"],"policy.md",b"Changed evidence.",ref)
            self.assertEqual(read_other_saved_cases(root,owner,{**query,"view":"fixed_matrix"}),{"state":"unavailable"})
