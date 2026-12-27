from base64 import b64decode
from contextlib import closing
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python import approved_passage_selection as passage


class OrdinaryApprovedPassageFixture:
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.case="c"*32
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            initial=drafts.initial();body=initial["body"]
            body["cases"].append({"id":self.case,"name":"Invite","condition":"New guest","outcome":"Guest comments without a paid seat."})
            body["active_case"]=self.case
            saved=drafts.save(initial["product"],initial["draft"],0,body)
        self.product=saved["product"]
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            store=EvidenceStore(db)
            self.ref=store.ingest(self.product,"Policy private title",b"Adjacent private bytes\r\nGuest comments.\r\nAnother private line.\r\n")
            self.other=store.ingest(self.product,"Other private title",b"Unrelated.\n")
        self.clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="9"*32,clock=self.clock)
        data={"product":self.product,"case_id":self.case,"draft":saved["draft"],"draft_revision":saved["revision"],
              "draft_receipt":saved["receipt"],"locators":[{"reference":self.ref,"start_line":2,"end_line":2}],
              "metadata":{"conditions":[{"condition":"New guest"}],"outcome":"Guest comments without a paid seat.",
                          "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
                          "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
        prepared=self.owner("prepare_baseline",data)
        self.assertEqual(prepared["state"],"review_required")
        approved=self.owner("approve_baseline",{**data,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32})
        self.assertEqual(approved["state"],"recorded")
        self.receipt=approved["receipt"];self.version=approved["version"]

    def selection(self,ref=None,start=2,end=2):
        return passage.select_current_passage(self.owner,self.product,self.case,self.receipt,self.version,
                                                self.ref if ref is None else ref,start,end)

class OrdinaryApprovedPassageTest(OrdinaryApprovedPassageFixture,unittest.TestCase):
    def test_exact_actual_ordinary_pinned_bytes_no_grant_no_mutation(self):
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        selected=self.selection();self.assertIsNotNone(selected)
        result=passage.read_candidate(self.owner,selected)
        self.assertEqual(set(result),{"reference","bytes"})
        self.assertEqual(b64decode(result["bytes"]),b"Guest comments.\r\n")
        for bad in ((self.ref,1,2),(self.ref,2,3),(self.ref,None,None),(self.other,1,1)):
            self.assertIsNone(self.selection(*bad))
        for bad in (replace(selected,fields=("reference","bytes","caption")),
                    replace(selected,receipt="a"*32),replace(selected,case_id="a"*32),
                    replace(selected,digest="a"*64),replace(selected,start_line=1)):
            self.assertIsNone(passage.read_candidate(self.owner,bad))
        fresh=ApprovalOwner(self.root,workspace_identity="1:1",session="a"*32,clock=self.clock)
        self.assertIsNone(passage.read_candidate(fresh,selected))
        foreign=ApprovalOwner(self.root,workspace_identity="foreign",session="9"*32,clock=self.clock)
        self.assertIsNone(passage.read_candidate(foreign,selected))
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")},before)

    def test_correction_between_read_and_projection_denies(self):
        selected=self.selection()
        real=passage._read_exact
        def correction(owner,binding):
            result=real(owner,binding)
            with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(self.product,"Correction",b"Changed source.\n",self.ref)
            return result
        with patch.object(passage,"_read_exact",side_effect=correction):
            self.assertIsNone(passage.read_candidate(self.owner,selected))
        self.assertIsNone(self.selection())
        self.assertIsNone(passage.read_candidate(self.owner,selected))
