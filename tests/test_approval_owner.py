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
from engine.python.local_product_diff import read_local_product_diff
from engine.python.draft_api import action as draft_action
from engine.python.overview_api import action as overview
from engine.python.local_attention import read_local_attention


class OwnerApprovalTests(TestCase):
    def test_ordinary_sqlite_draft_and_correction_block_stale_review_without_losing_receipt(self):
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
                other_ref=source.ingest(product,"Safeguard.md",b"Separate safeguard.\n")
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            fields={"product":product,"case_id":case_id}
            data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                  "locators":[{"reference":ref,"start_line":2,"end_line":2},
                              {"reference":other_ref,"start_line":None,"end_line":None}],"metadata":{
                    "conditions":[{"condition":"Next guest invite"}],
                    "outcome":"Guest comments without a paid editor seat.",
                    "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                    "exclusions":{"state":"recorded","items":["Existing guest invitations."]},
                    "questions":{"state":"recorded","items":["Earlier invite handling unresolved."]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            overview_request={"scope":"current","request":"a"*32}
            self.assertIsNone(overview(root,overview_request,approval_owner=owner)["decision"])
            self.assertNotIn("current_decision",read_local_attention(root,owner))
            query={**fields,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]}
            self.assertEqual(read_local_product_diff(root,owner,query),{"state":"unavailable"})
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

            # Restart the owner without rebuilding, rerunning or granting anything.
            self.assertEqual(fresh("recover_baseline_receipt",{**fields,"attempt":intent["attempt"]}),approved)
            view={**fields,"recorded_at":"2026-12-20T17:00:00Z","effective_at":"2026-12-20T17:00:00Z"}
            active=fresh("read_baseline",view)
            self.assertEqual(active["receipt"],approved["receipt"])
            self.assertEqual(active["selection"]["basis"]["pins"][0]["reference"],ref)
            changed={**intent,"locators":[{"reference":ref,"start_line":1,"end_line":1}]}
            self.assertEqual(fresh("approve_baseline",changed),{"state":"unavailable"})
            self.assertEqual(fresh("approve_baseline",intent),approved)
            self.assertEqual(fresh("read_baseline",{**view,"product":"d"*32}),{"state":"unavailable"})
            checks=CheckReviewOwner(fresh)
            check={**fields,"baseline_receipt":approved["receipt"],"expected_comment":True,"expected_seats":10}
            planned=checks("prepare_build_checks",check)
            self.assertEqual(planned["state"],"review_required")
            self.assertFalse((root/"reviewed-checks-v1.sqlite3").exists())
            sealed={**check,"choice":"approve_checks","attempt":"4"*32,"review_digest":planned["review_digest"]}
            self.assertEqual(checks("approve_build_checks",{**sealed,"expected_seats":11}),{"state":"unavailable"})
            self.assertFalse((root/"reviewed-checks-v1.sqlite3").exists())
            typed=checks("approve_build_checks",sealed)
            self.assertEqual(typed["expected_seats"],10)
            self.assertEqual(checks("approve_build_checks",sealed),typed)
            select_check={**fields,"baseline_receipt":approved["receipt"],"check_receipt":typed["check_receipt"]}
            self.assertEqual(CheckReviewOwner(owner)("read_build_checks",select_check),typed)

            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                body["cases"][-1]["outcome"]="Guest can view"
                current=drafts.save(product,saved["draft"],saved["revision"],body)
            current_query={**current,"case_id":case_id}
            before={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            diff=read_local_product_diff(root,fresh,current_query)
            self.assertEqual(diff["outcomes"][0]["status"],"outcome_changed")
            self.assertEqual(diff["accepted"]["receipt"],approved["receipt"])
            self.assertEqual(diff["protected"]["rows"][0]["status"],"fulfillment_unresolved")
            self.assertEqual(read_local_product_diff(root,fresh,query),{"state":"unavailable"})
            self.assertEqual(read_local_product_diff(root,fresh,{**current_query,"effective_at":view["effective_at"]}),
                             {"state":"unavailable"})
            summary=overview(root,overview_request,approval_owner=fresh)["decision"]
            self.assertEqual(summary["outcome"],data["metadata"]["outcome"])
            self.assertEqual(summary["conditions"],data["metadata"]["conditions"])
            self.assertNotIn("current_decision",read_local_attention(root,fresh))
            self.assertEqual(summary["protected"]["rows"][0]["text"],"Existing paid editors keep access.")
            self.assertNotIn("receipt",summary)
            self.assertIsNone(overview(root,overview_request,approval_owner=ApprovalOwner(
                root,workspace_identity="foreign",session="a"*32,clock=clock))["decision"])
            self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)
            reads=0
            corrections=[]
            def overlap_correction(*args):
                nonlocal reads
                reply=draft_action(*args)
                reads+=1
                if reads==2:
                    with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                        corrections.append(EvidenceStore(db).ingest(product,"Invitations.md",b"Correction\nEditors only after renewal.\n",ref))
                return reply
            with patch("engine.python.local_product_diff.draft_action", side_effect=overlap_correction):
                correction=read_local_product_diff(root,fresh,current_query,correction_preview=True)
            self.assertEqual(correction["state"],"baseline_needs_review")
            self.assertEqual(correction["source_correction"],{
                "previous_receipt":approved["receipt"], "draft":current_query["draft"],
                "draft_receipt":current_query["receipt"],
                "original":{"reference":ref,"start_line":2,"end_line":2,"text":"Existing paid editors keep access.\r\n"},
                "replacement":{"reference":corrections[0],"text":"Correction\nEditors only after renewal.\n"}})
            self.assertEqual(fresh("read_baseline",view),{"state":"needs_review"})
            self.assertEqual(overview(root,overview_request,approval_owner=fresh)["decision"],
                             {"state":"needs_review"})
            attention=read_local_attention(root,fresh)
            self.assertEqual(attention["current_decision"],"review_needed")
            self.assertEqual(attention["current_reason"],"linked_source_correction")
            self.assertEqual(set(attention),{"state","view","current_decision","current_reason"})
            self.assertEqual(attention["view"]["work"],[])
            self.assertEqual(attention,read_local_attention(root,fresh))
            self.assertFalse(attention["view"]["quiet"])
            self.assertEqual(attention["view"]["coverage"],"not_checked")
            self.assertNotIn("current_decision",read_local_attention(root,ApprovalOwner(
                root,workspace_identity="foreign",session="a"*32,clock=clock)))
            stable_paths=(root/"drafts-v1.sqlite3",root/"local-approvals-v1.sqlite3")
            stable_bytes=[path.read_bytes() for path in stable_paths]
            self.assertEqual(read_local_product_diff(root,fresh,current_query,correction_preview=True),correction)
            self.assertEqual([path.read_bytes() for path in stable_paths],stable_bytes)
            with closing(sqlite3.connect(stable_paths[0])) as db:
                original_body,=db.execute("SELECT body FROM draft_revisions WHERE receipt=?",(saved["receipt"],)).fetchone()
                db.execute("UPDATE draft_revisions SET body=? WHERE receipt=?",(original_body+" ",saved["receipt"]))
                db.commit()
                self.assertNotIn("source_correction",read_local_product_diff(root,fresh,current_query,correction_preview=True))
                db.execute("UPDATE draft_revisions SET body=? WHERE receipt=?",(original_body,saved["receipt"]))
                db.commit()

            self.assertNotIn("source_correction",read_local_product_diff(root,fresh,current_query))
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                db.execute("UPDATE evidence_revisions SET raw=? WHERE revision=?", (b"Wrong bytes", other_ref.split("#")[0]))
                db.commit()
            self.assertNotIn("source_correction",read_local_product_diff(root,fresh,current_query,correction_preview=True))
            self.assertNotIn("current_reason",read_local_attention(root,fresh))
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                db.execute("UPDATE evidence_revisions SET raw=? WHERE revision=?", (b"Separate safeguard.\n", other_ref.split("#")[0]))
                db.commit()

            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(product,"Invitations.md",b"Another correction.\n",ref)
            self.assertNotIn("current_reason",read_local_attention(root,fresh))
            self.assertEqual(read_local_product_diff(root,fresh,current_query),{
                "state":"baseline_needs_review","product":product,"case_id":case_id,"draft_revision":current["revision"]})
            self.assertEqual(read_local_product_diff(root,fresh,query),{"state":"unavailable"})
            self.assertEqual(read_local_product_diff(root,fresh,{**current_query,"case_id":"d"*32},correction_preview=True),{"state":"unavailable"})
            self.assertEqual(read_local_product_diff(root,fresh,{**current_query,"receipt":"d"*32},correction_preview=True),{"state":"unavailable"})
            fingerprint=(root/"local-approvals-v1.sqlite3").read_bytes()
            history=fresh("read_baseline_history",fields)
            self.assertEqual(history["versions"],[{"version":1,"receipt":approved["receipt"],
                "recorded_at":approved["recorded_at"],"draft_revision":saved["revision"],
                "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}])
            self.assertFalse(history["more"])
            as_of=fresh("read_baseline_history",view)
            self.assertEqual(as_of["versions"],history["versions"])
            self.assertEqual(as_of["historical_applicability"],"recorded_interval")
            self.assertEqual(as_of["cutoffs"],{"recorded_at":"2026-12-20T17:00:00.000000Z",
                                               "effective_at":"2026-12-20T17:00:00.000000Z"})
            for cutoff in ({"recorded_at":"2026-12-20T16:59:59Z"},{"effective_at":"2026-12-20T15:59:59Z"},
                           {"effective_at":"not UTC"},{"product":"d"*32}):
                self.assertEqual(fresh("read_baseline_history",{**view,**cutoff}),{"state":"unavailable"})
            self.assertEqual(fresh("read_baseline_history",{**fields,"effective_at":view["effective_at"]}),{"state":"unavailable"})
            selected={**fields,"receipt":approved["receipt"]}
            old=fresh("read_historical_decision",selected)
            self.assertEqual(old,{"state":"historical_decision",**selected,"version":1,
                **{k:data["metadata"][k] for k in ("conditions","outcome","protections","exclusions","questions")},
                "citations":[{k:pin[k] for k in ("reference","source_id","start_line","end_line","digest")}
                             for pin in active["selection"]["basis"]["pins"]]})
            for foreign in ({"case_id":"d"*32},{"product":"d"*32},{"receipt":"d"*32}):
                self.assertEqual(fresh("read_historical_decision",{**selected,**foreign}),{"state":"unavailable"})
            self.assertEqual(ApprovalOwner(root,workspace_identity="foreign",session="9"*32)(
                "read_historical_decision",selected),{"state":"unavailable"})

            self.assertEqual(fresh("read_baseline_history",{**fields,"product":"d"*32}),{"state":"unavailable"})
            self.assertEqual(fresh("read_baseline_history",{**fields,"case_id":"d"*32}),{"state":"unavailable"})
            self.assertEqual((root/"local-approvals-v1.sqlite3").read_bytes(),fingerprint)

            self.assertEqual(checks("read_build_checks",select_check),{"state":"unavailable"})
            with closing(sqlite3.connect(root/"local-approvals-v1.sqlite3")) as forged, forged:
                forged.execute("UPDATE approvals SET body=replace(body, ?, ?) WHERE receipt=?",
                               ("Guest comments without a paid editor seat.","Replaced outcome.",approved["receipt"]))
            self.assertEqual(fresh("read_historical_decision",selected),{"state":"unavailable"})
            self.assertEqual(fresh("recover_baseline_receipt",{**fields,"attempt":intent["attempt"]}),approved)
