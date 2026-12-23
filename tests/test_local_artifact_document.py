from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_artifact_document import LocalArtifactDocument


class LocalArtifactDocumentTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name)
        self.root=self.parent/"workspace"
        self.root.mkdir(mode=0o700)
        self.dest=self.parent/"exports"
        self.dest.mkdir(mode=0o700)
        case="c"*32
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            initial=drafts.initial()
            body=initial["body"]
            body["cases"].append({"id":case,"name":"Invitation behavior","condition":"Next guest invite",
                                  "outcome":"Guest comments without a paid editor seat."})
            body["active_case"]=case
            saved=drafts.save(initial["product"],initial["draft"],0,body)
        product=saved["product"]
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            self.ref=EvidenceStore(db).ingest(product,"Invitations.md",b"Policy\r\nExisting paid editors keep access.\r\n")
        clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="9"*32,clock=clock)
        self.saved=saved;self.body=body
        self.citation={"reference":self.ref,"start_line":2,"end_line":2}
        data={"product":product,"case_id":case,"draft":saved["draft"],"draft_revision":saved["revision"],
              "draft_receipt":saved["receipt"],"locators":[self.citation],"metadata":{
                "conditions":[{"condition":"Next guest invite","role":"guest"}],
                "outcome":"Guest comments without a paid editor seat.",
                "protections":{"state":"recorded","items":["Existing paid editors keep access.","Paid seats stay at 10."]},
                "exclusions":{"state":"recorded","items":["Existing guest invitations."]},
                "questions":{"state":"unknown","items":[]},
                "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
        pending=self.owner("prepare_baseline",data)
        self.assertEqual(pending["state"],"review_required")
        accepted=self.owner("approve_baseline",{**data,"choice":"approve_selected",
                    "review_digest":pending["review_digest"],"attempt":"1"*32})
        self.assertEqual(accepted["state"],"recorded")
        self.request={"product":product,"case_id":case,"draft":saved["draft"],"revision":saved["revision"],
            "receipt":saved["receipt"],"baseline_receipt":accepted["receipt"],"baseline_version":accepted["version"],
            "citation":self.citation,"audience":"qa","format":"html","include_quote":True}
        self.documents=LocalArtifactDocument(self.owner)

    def choice(self,preview):
        return {"ticket":preview["ticket"],"digest":preview["digest"],"choice":"save_reviewed_copy","format":preview["format"]}

    def destination(self):
        info=self.dest.stat()
        return {"path":str(self.dest),"device":info.st_dev,"inode":info.st_ino}

    def test_actual_private_files_exact_two_formats_no_workspace_mutation(self):
        before={p.name:p.read_bytes() for p in self.root.iterdir()}
        for fmt,filename in (("html","ProductBrain-brief.html"),("markdown","ProductBrain-brief.md")):
            preview=self.documents.prepare({**self.request,"format":fmt})
            self.assertEqual(preview["state"],"document_preview")
            self.assertEqual(preview["digest"],sha256(preview["document"].encode()).hexdigest())
            result=self.documents.save_reviewed(self.choice(preview),self.destination())
            self.assertEqual(result,{"state":"saved_private_copy","filename":filename,"digest":preview["digest"]})
            file=self.dest/filename
            self.assertEqual(file.read_bytes(),preview["document"].encode())
            self.assertEqual(file.stat().st_mode&0o777,0o600)
            text=file.read_bytes().decode()
            for phrase in ("Guest comments without a paid editor seat.","Existing paid editors keep access.",
                           "Paid seats stay at 10.","Existing guest invitations.","Not established",
                           "Linked source is the reviewed context","are unverified"):
                self.assertIn(phrase,text)
            self.assertNotIn(str(self.root),text)
            self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
            if fmt=="html":
                self.assertIn("default-src 'none'",text)
                self.assertIn('href="#source-1"',text)
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()),["ProductBrain-brief.html","ProductBrain-brief.md"])
        self.assertEqual({p.name:p.read_bytes() for p in self.root.iterdir()},before)

    def test_scope_role_format_cancel_and_new_preview_invalidate(self):
        for change in ({"audience":"investor"},{"format":"pdf"},{"baseline_receipt":"e"*32},
                       {"product":"e"*32},{"case_id":"e"*32},{"citation":{**self.citation,"start_line":1}},
                       {"receipt":"e"*32},{"include_quote":"true"},{"recipient":"external"}):
            self.assertEqual(self.documents.prepare({**self.request,**change}),{"state":"unavailable"})
        preview=self.documents.prepare(self.request)
        second=self.documents.prepare({**self.request,"format":"markdown"})
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(self.documents.save_reviewed(self.choice(second),self.destination()),{"state":"unavailable"})
        preview=self.documents.prepare(self.request)
        self.documents.cancel({"ticket":preview["ticket"]})
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        preview=self.documents.prepare(self.request)
        self.assertEqual(LocalArtifactDocument(self.owner).save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_no_overwrite_symlink_directory_replacement_or_workspace_write(self):
        prior=self.dest/"ProductBrain-brief.html"
        prior.write_bytes(b"do not overwrite")
        preview=self.documents.prepare(self.request)
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(prior.read_bytes(),b"do not overwrite")
        prior.unlink()
        prior.symlink_to(self.root/"drafts-v1.sqlite3")
        preview=self.documents.prepare(self.request)
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertTrue(prior.is_symlink())
        prior.unlink()
        destination=self.destination()
        self.dest.rename(self.parent/"old-exports")
        self.dest.mkdir(mode=0o700)
        preview=self.documents.prepare(self.request)
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),destination),{"state":"unavailable"})
        self.assertEqual(list((self.parent/"old-exports").iterdir()),[])
        preview=self.documents.prepare(self.request)
        stat=self.root.stat()
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),
                         {"path":str(self.root),"device":stat.st_dev,"inode":stat.st_ino}),{"state":"unavailable"})
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_corrected_evidence_and_changed_saved_revision_deny(self):
        preview=self.documents.prepare(self.request)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.request["product"],"Invitations.md",b"Policy\nChanged.\n",self.ref)
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(self.documents.prepare(self.request),{"state":"unavailable"})
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_final_evidence_recheck_before_publication(self):
        preview=self.documents.prepare(self.request)
        from engine.python import local_artifact_document as module
        original=module._document
        calls=0
        def race(owner,request):
            nonlocal calls
            calls+=1
            if calls==2:
                with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
                    EvidenceStore(db).ingest(request["product"],"Invitations.md",b"Policy\nChanged.\n",self.ref)
            return original(owner,request)
        with patch.object(module,"_document",side_effect=race):
            self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(calls,2)
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_draft_change_and_format_mismatch_require_new_owner_review(self):
        preview=self.documents.prepare(self.request)
        self.assertEqual(self.documents.save_reviewed({**self.choice(preview),"format":"markdown"},self.destination()),{"state":"unavailable"})
        preview=self.documents.prepare({**self.request,"include_quote":False})
        self.assertEqual(preview["state"],"document_preview")
        self.assertNotIn("<blockquote>",preview["document"])
        self.assertNotIn("Excerpt:",preview["preview_text"])
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            body=self.body
            body["cases"][-1]["outcome"]="Different unapproved outcome."
            drafts.save(self.saved["product"],self.saved["draft"],self.saved["revision"],body)
        self.assertEqual(self.documents.save_reviewed(self.choice(preview),self.destination()),{"state":"unavailable"})
        self.assertEqual(self.documents.prepare(self.request),{"state":"unavailable"})
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_final_folder_exchange_during_review_never_publishes(self):
        preview=self.documents.prepare(self.request)
        destination=self.destination()
        from engine.python import local_artifact_document as module
        original=module._document
        calls=0
        def exchange(owner,request):
            nonlocal calls
            calls+=1
            if calls==2:
                self.dest.rename(self.parent/"moved-exports")
                self.dest.mkdir(mode=0o700)
            return original(owner,request)
        with patch.object(module,"_document",side_effect=exchange):
            self.assertEqual(self.documents.save_reviewed(self.choice(preview),destination),{"state":"unavailable"})
        self.assertEqual(calls,2)
        self.assertEqual(list(self.dest.iterdir()),[])
        self.assertEqual(list((self.parent/"moved-exports").iterdir()),[])
