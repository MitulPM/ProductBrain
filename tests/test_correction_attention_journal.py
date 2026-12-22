from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.correction_attention_journal import CorrectionAttentionJournal


class CorrectionAttentionTests(TestCase):
    def test_actual_correction_deferral_restart_date_scope_and_ambiguity(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case_id="c"*32
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial()
                body=empty["body"]
                body["cases"].append({"id":case_id,"name":"Invitation behavior","condition":"Next guest invite",
                                      "outcome":"Guest comments without a paid seat."})
                body["active_case"]=case_id
                saved=drafts.save(empty["product"],empty["draft"],0,body)
            product=saved["product"]
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                ref=EvidenceStore(db).ingest(product,"Invitations.md",b"Policy\r\nExisting paid editors keep access.\r\n")
            now=[datetime(2026,12,20,17,tzinfo=timezone.utc)]
            clock=lambda:now[0]
            fields={"product":product,"case_id":case_id}
            data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                  "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                    "conditions":[{"condition":"Next guest invite"}],
                    "outcome":"Guest comments without a paid seat.",
                    "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                    "exclusions":{"state":"recorded","items":["Existing invitations."]},
                    "questions":{"state":"recorded","items":["Earlier invitation unresolved."]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            prepared=owner("prepare_baseline",data)
            approved=owner("approve_baseline",{**data,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32})
            self.assertEqual(approved["state"],"recorded")
            request={**fields,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]}
            from engine.python.local_correction_deferral import action
            path_adapter=root/"correction-attention-v1.sqlite3"
            self.assertEqual(action(owner,"read_current_correction_deferral")["correction"],"unknown")
            self.assertFalse(path_adapter.exists())
            self.assertEqual(action(owner,"defer_current_correction",{})["state"],"unavailable")
            self.assertFalse(path_adapter.exists())
            path=root/"attention-test.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                journal=CorrectionAttentionJournal(db,owner)
                self.assertEqual(journal.read(owner,request)["correction"],"unknown")
                self.assertEqual(journal.read(object(),request),{"state":"unavailable"})
                with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as evidence:
                    revised=EvidenceStore(evidence).ingest(product,"Invitations.md",b"Correction.\n",ref)
                stable={p:p.read_bytes() for p in root.glob("*.sqlite3") if p!=path}
                adapter_view=action(owner,"read_current_correction_deferral")
                self.assertEqual(adapter_view["correction"],"linked_source_correction")
                self.assertFalse(path_adapter.exists())
                adapter_command={"choice":"defer","event":adapter_view["event"],"pin":adapter_view["pin"],
                                 "attempt":"e"*32,"until":None}
                self.assertEqual(action(owner,"defer_current_correction",{**adapter_command,"pin":"0"*64})["state"],"review_again")
                self.assertFalse(path_adapter.exists())
                adapter_receipt=action(owner,"defer_current_correction",adapter_command)
                self.assertEqual(adapter_receipt["state"],"recorded")
                self.assertTrue(action(owner,"read_current_correction_deferral")["deferred"])
                self.assertFalse(action(owner,"read_current_correction_deferral",{})["state"]=="review_needed")
                self.assertEqual(path_adapter.stat().st_mode & 0o777,0o600)
                self.assertEqual(path_adapter.unlink(),None)

                view=journal.read(owner,request)
                self.assertEqual(view["correction"],"linked_source_correction")
                self.assertFalse(view["deferred"])
                command={"choice":"defer","event":view["event"],"pin":view["pin"],"attempt":"a"*32,
                         "until":"2026-12-20T18:00:00Z"}
                self.assertEqual(journal.defer(owner,request,{**command,"pin":"f"*64}),{"state":"review_again"})
                recorded=journal.defer(owner,request,command)
                self.assertEqual(recorded["state"],"recorded")
                self.assertEqual(journal.defer(owner,request,command),recorded)
                self.assertEqual(journal.defer(owner,request,{**command,"attempt":"b"*32}),{"state":"review_again"})
                self.assertEqual(journal.read(owner,request)["state"],"review_needed")
                self.assertTrue(journal.read(owner,request)["deferred"])
            fresh=ApprovalOwner(root,workspace_identity="1:1",session="a"*32,clock=clock)
            with closing(sqlite3.connect(path)) as db:
                journal=CorrectionAttentionJournal(db,fresh)
                self.assertEqual(journal.defer(fresh,request,command),recorded)
                self.assertTrue(journal.read(fresh,request)["deferred"])
                self.assertEqual(journal.read(fresh,{**request,"case_id":"d"*32})["correction"],"unknown")
                self.assertEqual(journal.read(owner,request),{"state":"unavailable"})
                outsider=ApprovalOwner(root,workspace_identity="different",session="a"*32,clock=clock)
                foreign=CorrectionAttentionJournal(db,outsider)
                self.assertEqual(foreign.read(outsider,request)["correction"],"unknown")
                self.assertEqual(foreign.defer(outsider,request,command),{"state":"review_again"})
                now[0]=datetime(2026,12,20,18,tzinfo=timezone.utc)
                expired=journal.read(fresh,request)
                self.assertFalse(expired["deferred"])
                self.assertEqual(expired["prior_deferral"]["receipt"],recorded["receipt"])
                later={**command,"attempt":"b"*32,"pin":expired["pin"],"until":None}
                self.assertEqual(journal.defer(fresh,request,later)["state"],"recorded")
                self.assertTrue(journal.read(fresh,request)["deferred"])
                # An edited stored receipt does not produce a quiet/deferral.
                row=db.execute("SELECT receipt FROM correction_deferrals WHERE attempt=?",("b"*32,)).fetchone()[0]
                with db: db.execute("UPDATE correction_deferrals SET receipt=? WHERE attempt=?",("0"*64,"b"*32))
                self.assertEqual(journal.read(fresh,request),{"state":"review_needed","coverage":"not_checked","correction":"unknown"})
                with db: db.execute("UPDATE correction_deferrals SET receipt=? WHERE attempt=?",(row,"b"*32))
                self.assertEqual({p:p.read_bytes() for p in stable},stable)
                # A unique explicit later correction does not inherit the
                # earlier exact deferral, and does not infer materiality.
                with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as evidence:
                    newest=EvidenceStore(evidence).ingest(product,"Invitations.md",b"Second changed policy.\n",revised)
                changed=journal.read(fresh,request)
                self.assertEqual(changed["correction"],"linked_source_correction")
                self.assertFalse(changed["deferred"])
                self.assertNotEqual(changed["event"],view["event"])
                self.assertEqual(changed["change"],"different_linked_revision_or_approval")
                self.assertEqual(changed["earlier_deferral"]["receipt"],row)
                self.assertEqual(journal.read(fresh,request),changed)
                self.assertEqual(journal.defer(fresh,request,later),{"state":"review_again"})
                self.assertEqual(fresh.correction_context(product,case_id,saved["draft"],"2026-12-20T18:00:00.000000Z")["replacement"]["reference"],newest)
                with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as evidence:
                    EvidenceStore(evidence).ingest(product,"Invitations.md",b"Competing successor.\n",revised)
                self.assertEqual(journal.read(fresh,request),{"state":"review_needed","coverage":"not_checked","correction":"unknown"})
                self.assertEqual(db.execute("SELECT count(*) FROM correction_deferrals").fetchone(),(2,))
                self.assertEqual({p:p.read_bytes() for p in stable if p.name!="evidence-v1.sqlite3"},
                                 {p:b for p,b in stable.items() if p.name!="evidence-v1.sqlite3"})
