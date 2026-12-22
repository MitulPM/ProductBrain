from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.approval_owner import ApprovalOwner
from engine.python.overview_api import action as overview


class ProductCaseUnderstanding(unittest.TestCase):
    def seed(self,root,owner_root=None,identity="1:1"):
        initial=draft(root,"read_draft",None)["record"]
        ids=[initial["body"]["active_case"],"b"*32,"c"*32,"d"*32]
        cases=[{"id":ids[0],"name":"Guest access","condition":"New invitation","outcome":"Comment without another seat"},
               {"id":ids[1],"name":"Team invites","condition":"Team owner invitation","outcome":"Keep editing access"},
               {"id":ids[2],"name":"Old invitations","condition":"Earlier invitation","outcome":"Read only"},
               {"id":ids[3],"name":"Unconfirmed cohort","condition":"Unknown eligibility","outcome":"Private proposal"}]
        body={"title":"Invitation decisions","active_case":ids[0],"cases":cases}
        saved=draft(root,"save_draft",{"revision":0,"body":body})
        owner=ApprovalOwner(owner_root or root,workspace_identity=identity,session="9"*32,clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
        refs=[];receipts=[]
        for i,case in enumerate(cases[:3]):
            raw=("Exact owner observation %d.\r\n%s.\r\n"%(i+1,case["outcome"])).encode()
            ref=evidence(root,"add_evidence",{"caption":"Policy %d.md"%(i+1),"bytes":b64encode(raw).decode(),"replaces":None})["reference"]
            refs.append(ref)
            request={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
              "locators":[{"reference":ref,"start_line":2,"end_line":2}],
              "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                          "protections":{"state":"recorded","items":["Paid editors retain access"]},
                          "exclusions":{"state":"none","items":[]},"questions":{"state":"recorded","items":["Earlier invitation eligibility unresolved"]},
                          "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            reviewed=owner("prepare_baseline",request)
            self.assertEqual(reviewed["state"],"review_required")
            saved_receipt=owner("approve_baseline",{**request,"choice":"approve_selected","review_digest":reviewed["review_digest"],"attempt":str(i+1)*32})
            self.assertEqual(saved_receipt["state"],"recorded")
            receipts.append(saved_receipt["receipt"])
        return saved,body,owner,refs,receipts

    def test_multi_case_current_receipts_unknown_and_correction_are_distinct(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            saved,body,owner,refs,receipts=self.seed(root)
            correction=evidence(root,"add_evidence",{"caption":"Policy 3.md","bytes":b64encode(b"Review changed.\r\n").decode(),"replaces":refs[2]})
            self.assertEqual(correction["state"],"added")
            body["cases"][1]["outcome"]="Unapproved proposal to revoke access"
            draft(root,"save_draft",{"revision":saved["revision"],"body":body})
            before={p:p.read_bytes() for p in root.glob("*.sqlite3")}
            query={"scope":"current-case-understanding","request":"f"*32}
            result=overview(str(root),query,approval_owner=owner)
            self.assertEqual(result["state"],"case_understanding")
            self.assertEqual((result["total"],result["partial"],result["product"]),(4,False,saved["product"]))
            rows=result["rows"]
            self.assertEqual([row["state"] for row in rows],["approved","approved","needs_review","unknown"])
            self.assertEqual(rows[0]["receipt"],receipts[0])
            self.assertEqual(rows[1]["receipt"],receipts[1])
            self.assertEqual(rows[1]["outcome"],"Keep editing access")
            self.assertEqual(rows[1]["proposal_state"],"outcome_changed")
            self.assertEqual(rows[1]["conditions"],[{"condition":"Team owner invitation"}])
            self.assertEqual(rows[1]["citations"][0]["reference"],refs[1])
            self.assertEqual(rows[1]["citations"][0]["digest"],sha256(b"Keep editing access.\r\n").hexdigest())
            self.assertEqual(rows[1]["citations"][0]["start_line"],2)
            self.assertEqual(rows[1]["open_questions"]["rows"][0]["text"],"Earlier invitation eligibility unresolved")
            self.assertNotIn("outcome",rows[2]);self.assertNotIn("citations",rows[2])
            self.assertNotIn("outcome",rows[3]);self.assertNotIn("citations",rows[3])
            self.assertEqual([result[key] for key in ("purpose","goals","features")],["not_recorded_in_view"]*3)
            self.assertEqual(result["measured_outcomes"],"not_checked")
            self.assertEqual({p:p.read_bytes() for p in root.glob("*.sqlite3")},before)

    def test_descriptor_owner_does_not_resolve_to_replaced_path(self):
        from engine.python.workspace_ipc import owner_identity
        from engine.python.workspace_lock import own_workspace
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owned=f"/proc/self/fd/{fd}"
                saved,body,owner,refs,receipts=self.seed(root,owned,owner_identity(fd).workspace)
                moved=Path(directory)/"original";root.rename(moved);root.mkdir(mode=0o700)
                replacement=draft(root,"read_draft",None)["record"]
                result=overview(owned,{"scope":"current-case-understanding","request":"f"*32},approval_owner=owner)
                self.assertEqual(result["product"],saved["product"])
                self.assertNotEqual(result["product"],replacement["product"])
                self.assertEqual(result["rows"][1]["receipt"],receipts[1])
                self.assertEqual(result["rows"][1]["citations"][0]["reference"],refs[1])
                self.assertFalse((root/"local-approvals-v1.sqlite3").exists())

    def test_mid_read_correction_withholds_whole_summary(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            _,body,owner,refs,_=self.seed(root)
            case=body["cases"][1]["id"]
            class Race:
                def __init__(self):self.count=0;self.clock=owner.clock
                def __call__(self,operation,value):
                    if operation=="read_baseline" and value["case_id"]==case:
                        self.count+=1
                        if self.count==2:
                            evidence(root,"add_evidence",{"caption":"Policy 2.md","bytes":b64encode(b"Material correction.\r\n").decode(),"replaces":refs[1]})
                    return owner(operation,value)
            query={"scope":"current-case-understanding","request":"f"*32}
            race=Race()
            self.assertEqual(overview(root,query,approval_owner=race),{"state":"unavailable"})
            self.assertEqual(race.count,2)

    def test_empty_and_capped_saved_cases_keep_unknowns(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            initial=draft(root,"read_draft",None)["record"]
            query={"scope":"current-case-understanding","request":"f"*32}
            self.assertEqual(overview(root,query)["rows"],[])
            cases=[{"id":initial["body"]["active_case"],"name":"Active","condition":"Unknown","outcome":"Draft"}]
            cases.extend({"id":format(i,"032x"),"name":"Case "+str(i),"condition":"","outcome":None} for i in range(1,12))
            saved=draft(root,"save_draft",{"revision":0,"body":{"title":"Draft","active_case":cases[0]["id"],"cases":cases}})
            self.assertEqual(saved["state"],"saved")
            result=overview(root,query)
            self.assertEqual((len(result["rows"]),result["total"],result["partial"]),(10,12,True))
            self.assertTrue(all(row["state"]=="unknown" and "outcome" not in row for row in result["rows"]))
