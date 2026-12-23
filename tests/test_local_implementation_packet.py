from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_implementation_packet import preview_implementation_packet as preview
from engine.python.local_pasted_proposal import pasted_proposal, review_pasted_proposal
from engine.python.local_recipient_assignment import BoundRecipient, resolve_assignment_scope


class ImplementationPacketTests(TestCase):
    def test_exact_private_packet_and_stale_authority(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case_id="c"*32
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial()
                body=empty["body"]
                body["cases"].append({"id":case_id,"name":"Invitation behavior","condition":"Next guest invite",
                                      "outcome":"Guest comments without a paid editor seat."})
                body["active_case"]=case_id
                saved=drafts.save(empty["product"],empty["draft"],0,body)
            product=saved["product"]
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                source=EvidenceStore(db)
                ref=source.ingest(product,"Invitations.md",b"Policy\r\nExisting paid editors keep access.\r\n")
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            fields={"product":product,"case_id":case_id}
            data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                  "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                    "conditions":[{"condition":"Next guest invite"}],
                    "outcome":"Guest comments without a paid editor seat.",
                    "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                    "exclusions":{"state":"recorded","items":["Existing guest invitations."]},
                    "questions":{"state":"recorded","items":["Earlier invite handling unresolved."]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            prepared=owner("prepare_baseline",data)
            self.assertEqual(prepared["state"],"review_required")
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            intent={**data,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32}
            fresh=ApprovalOwner(root,workspace_identity="1:1",session="a"*32,clock=clock)
            self.assertEqual(fresh("approve_baseline",intent),{"state":"review_again"})
            no_choice={**intent,"choice":"save"}
            self.assertEqual(owner("approve_baseline",no_choice),{"state":"unavailable"})
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            approved=owner("approve_baseline",intent)
            self.assertEqual(approved["state"],"recorded")
            self.assertEqual((root/"local-approvals-v1.sqlite3").stat().st_mode & 0o777,0o600)

            packet_request={**fields,"baseline_receipt":approved["receipt"],"baseline_version":approved["version"],
                            "citation":data["locators"][0],"check_receipt":None}
            before={p.name:p.read_bytes() for p in root.iterdir()}
            initial=preview(owner,packet_request)
            self.assertEqual(initial["packet"]["checks"],{"state":"missing_or_ambiguous"})
            self.assertEqual(preview(owner,packet_request),initial)
            self.assertEqual({p.name:p.read_bytes() for p in root.iterdir()},before)
            self.assertEqual(set(initial["packet"]),{"schema","case","decision","conditions","outcome","protections",
                   "exclusions","questions","citation","checks","transfer_allowed"})
            self.assertIs(initial["packet"]["transfer_allowed"],False)
            self.assertNotIn("Policy",str(initial))
            self.assertNotIn("Invitations.md",str(initial))
            self.assertNotIn(str(root),str(initial))
            checks=CheckReviewOwner(owner)
            check={**fields,"baseline_receipt":approved["receipt"],"expected_comment":True,"expected_seats":10}
            planned=checks("prepare_build_checks",check)
            typed=checks("approve_build_checks",{**check,"choice":"approve_checks",
                   "attempt":"4"*32,"review_digest":planned["review_digest"]})
            selected={**packet_request,"check_receipt":typed["check_receipt"]}
            before={p.name:p.read_bytes() for p in root.iterdir()}
            verified=preview(owner,selected)
            self.assertEqual(verified,preview(owner,packet_request))
            self.assertEqual(verified["packet"]["checks"],{"state":"reviewed","receipt":typed["check_receipt"],
                   "expected_comment":True,"expected_seats":10})
            self.assertNotEqual(verified["packet_digest"],initial["packet_digest"])
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                recipient=BoundRecipient("a"*32,"b"*64,frozenset({"deliver-reviewed-packet"}))
                chosen=resolve_assignment_scope(owner,drafts,selected,verified["packet_digest"],recipient,
                                                "deliver-reviewed-packet")
                self.assertEqual(chosen.approval_receipt,approved["receipt"])
                self.assertEqual(chosen.draft_receipt,saved["receipt"])
                self.assertEqual(chosen.project_fingerprint,recipient.project_fingerprint)
                self.assertIsNone(resolve_assignment_scope(owner,drafts,selected,initial["packet_digest"],recipient,
                                                           "deliver-reviewed-packet"))
                self.assertIsNone(resolve_assignment_scope(owner,drafts,selected,verified["packet_digest"],recipient,
                                                           "stage-proposal"))
                self.assertIsNone(resolve_assignment_scope(owner,drafts,selected,verified["packet_digest"],
                                                           {"project":"b"*64},"deliver-reviewed-packet"))

            for change in ({"baseline_version":2},{"baseline_receipt":"e"*32},
                  {"check_receipt":"e"*32},{"product":"e"*32},{"case_id":"e"*32},
                  {"citation":{**selected["citation"],"start_line":1}},{"transfer_allowed":True}):
                with self.subTest(change=change):
                    self.assertEqual(preview(owner,{**selected,**change}),{"state":"unavailable"})
            self.assertEqual({p.name:p.read_bytes() for p in root.iterdir()},before)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                wrong=EvidenceStore(db).ingest(product,"Invitations.md",b"Policy\r\nExisting paid editors keep access.\r\n")
            self.assertNotEqual(wrong,ref)
            self.assertEqual(preview(owner,{**selected,"citation":{**selected["citation"],"reference":wrong}}),{"state":"unavailable"})
            original_call=CheckReviewOwner.__call__
            corrected=None
            def resolve_then_correct(wrapper,operation,payload):
                nonlocal corrected
                result=original_call(wrapper,operation,payload)
                if operation=="read_build_checks" and result.get("state")=="reviewed_checks":
                    with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                        corrected=EvidenceStore(db).ingest(product,"Invitations.md",b"Corrected evidence.\n",ref)
                return result
            with patch.object(CheckReviewOwner,"__call__",resolve_then_correct):
                self.assertEqual(preview(owner,selected),{"state":"unavailable"})
            self.assertIsNotNone(corrected)
            self.assertEqual(preview(owner,selected),{"state":"unavailable"})
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertIsNone(resolve_assignment_scope(owner,drafts,selected,verified["packet_digest"],recipient,
                                                           "deliver-reviewed-packet"))

            whole={"reference":corrected,"start_line":None,"end_line":None}
            whole_data={**data,"locators":[whole]}
            pending=owner("prepare_baseline",whole_data)
            accepted=owner("approve_baseline",{**whole_data,"choice":"approve_selected",
                          "review_digest":pending["review_digest"],"attempt":"5"*32})
            request={**packet_request,"baseline_receipt":accepted["receipt"],
                     "baseline_version":accepted["version"],"citation":whole}
            self.assertEqual(preview(owner,request)["packet"]["citation"],whole)
            for start,end in ((None,1),(1,None),(0,1),(2,1),(1,2),(1,1),(True,True)):
                with self.subTest(start=start,end=end):
                    self.assertEqual(preview(owner,{**request,"citation":{**whole,
                        "start_line":start,"end_line":end}}),{"state":"unavailable"})


            packet=preview(owner,request)
            prepared_paste={"packet":request,"packet_digest":packet["packet_digest"]}
            submission={"choice":"stage_pasted_wording","outcome":"New guests can add one comment without another seat."}
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertEqual(pasted_proposal(owner,drafts,prepared_paste,submission=submission)["state"],
                                 "pending-review")
                checked=review_pasted_proposal(owner,drafts,prepared_paste)
                self.assertEqual(checked["comparison"]["approved"]["outcome"],data["metadata"]["outcome"])
                self.assertEqual(checked["comparison"]["proposal"]["status"],"not-approved")
                intent={"choice":"use_proposal_in_draft","review_digest":checked["review_digest"]}
                for wrong in ({**intent,"choice":"approve_selected"}, {**intent,"review_digest":"z"*64},
                              {**intent,"outcome":"Another outcome."}):
                    self.assertEqual(review_pasted_proposal(owner,drafts,prepared_paste,choice=wrong),
                                     {"state":"unavailable"})
                self.assertEqual(drafts.read(product,saved["draft"])["receipt"],saved["receipt"])
                adopted=review_pasted_proposal(owner,drafts,prepared_paste,choice=intent)
                self.assertEqual(adopted["state"],"saved-to-draft")
                self.assertEqual(adopted["draft"]["revision"],saved["revision"]+1)
                self.assertEqual(review_pasted_proposal(owner,drafts,prepared_paste,choice=intent),{"state":"unavailable"})
                self.assertEqual(preview(owner,request),packet)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertEqual(drafts.read(product,saved["draft"])["body"]["cases"][-1]["outcome"],submission["outcome"])
                self.assertEqual(review_pasted_proposal(fresh,drafts,prepared_paste,choice=intent),{"state":"unavailable"})
                self.assertEqual(preview(fresh,request),packet)
