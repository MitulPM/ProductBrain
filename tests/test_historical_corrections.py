"""Exact current correction lineage scoped to an immutable historical owner receipt."""
from contextlib import closing
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore


class HistoricalCorrections(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/"evidence-v1.sqlite3"
        self.when=datetime(2026,12,20,17,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="a"*32,clock=lambda:self.when)
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            initial=drafts.initial()
            self.product=initial["product"];self.case=initial["body"]["active_case"]
            self.body={**initial["body"],"cases":[{"id":self.case,"name":"Guests","condition":"New invitation",
                "outcome":"Guests may comment."}]}
            self.draft=drafts.save(self.product,initial["draft"],0,self.body)
        self.raw=b"Unselected heading.\r\nGuests may comment.\r\n"
        self.ref=self.ingest(self.raw)
        self.independent=self.ingest(b"Independent source, same name.\n")
        self.old=self.approve([{"reference":self.ref,"start_line":2,"end_line":2},
                              {"reference":self.independent,"start_line":None,"end_line":None}],"1"*32)
        self.scope={"product":self.product,"case_id":self.case,"receipt":self.old["receipt"]}
        self.original=self.owner("read_historical_decision",self.scope)

    def ingest(self,raw,prior=None):
        with closing(sqlite3.connect(self.source)) as db:
            return EvidenceStore(db).ingest(self.product,"Policy.md",raw,prior)

    def approve(self,locators,attempt):
        request={"product":self.product,"case_id":self.case,"draft":self.draft["draft"],
                 "draft_revision":self.draft["revision"],"draft_receipt":self.draft["receipt"],
                 "locators":locators,"metadata":{"conditions":[{"condition":"New invitation"}],
                     "outcome":self.body["cases"][0]["outcome"],"protections":{"state":"none","items":[]},
                     "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                     "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
        review=self.owner("prepare_baseline",request)
        self.assertEqual(review["state"],"review_required")
        result=self.owner("approve_baseline",{**request,"choice":"approve_selected","attempt":attempt,
            "review_digest":review["review_digest"]})
        self.assertEqual(result["state"],"recorded")
        return result

    def read(self,**extra):
        return self.owner("read_historical_decision",{**self.scope,"context":"linked_corrections_now",**extra})

    def bytes(self):
        return {p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}

    def test_exact_empty_and_receipt_binding(self):
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"historical_corrections_now",**self.scope,"version":1,"corrections":[]})
        for foreign in ({"product":"d"*32},{"case_id":"d"*32},{"receipt":"d"*32},
                        {"context":"other"},{"reference":self.independent}):
            self.assertEqual(self.read(**foreign),{"state":"unavailable"})
        self.assertEqual(ApprovalOwner(self.root,workspace_identity="foreign",session="a"*32)(
            "read_historical_decision",{**self.scope,"context":"linked_corrections_now"}),{"state":"unavailable"})
        self.assertEqual(self.owner("read_historical_decision",self.scope),self.original)
        self.assertEqual(self.bytes(),before)

    def test_two_links_and_later_approval_preserve_historical_original(self):
        middle=self.ingest(b"Intermediate wording.\r\n",self.ref)
        replacement=b"Latest owner source, not a decision.\r\n"
        newest=self.ingest(replacement,middle)
        self.when=datetime(2026,12,20,18,tzinfo=timezone.utc)
        self.body["cases"][0]["outcome"]="Guests require review."
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            self.draft=drafts.save(self.product,self.draft["draft"],self.draft["revision"],self.body)
        new=self.approve([{"reference":newest,"start_line":None,"end_line":None}],"2"*32)
        before=self.bytes()
        answer=self.read()
        pin=self.original["citations"][0]
        self.assertEqual(answer,{"state":"historical_corrections_now",**self.scope,"version":1,
            "corrections":[{"original":{**pin,"caption":"Policy.md","text":"Guests may comment.\r\n"},
                "replacement":{"reference":newest,"source_id":pin["source_id"],"start_line":None,"end_line":None,
                    "digest":sha256(replacement).hexdigest(),"caption":"Policy.md","text":replacement.decode()},
                "links":2}]})
        self.assertEqual(self.read(receipt=new["receipt"])["corrections"],[])
        fresh=ApprovalOwner(self.root,workspace_identity="1:1",session="b"*32,clock=lambda:self.when)
        self.assertEqual(fresh("read_historical_decision",self.scope),self.original)
        self.assertEqual(fresh("read_historical_decision",{**self.scope,"context":"linked_corrections_now"}),answer)
        self.assertEqual(self.bytes(),before)

    def test_branch_and_damaged_intermediate_fail_closed(self):
        middle=self.ingest(b"Middle.\n",self.ref)
        newest=self.ingest(b"Latest.\n",middle)
        # Corrupt the middle bytes while the endpoint remains untouched.
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                       (b"Altered.\n",self.product,middle.removesuffix("#text")))
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.bytes(),before)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                       (b"Middle.\n",self.product,middle.removesuffix("#text")))
        self.assertEqual(self.read()["corrections"][0]["replacement"]["reference"],newest)
        self.ingest(b"Conflicting branch.\n",self.ref)
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.owner("read_historical_decision",self.scope),self.original)
        self.assertEqual(self.bytes(),before)

    def test_cross_source_link_and_cycle_refused(self):
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("INSERT INTO explicit_evidence_revisions VALUES (?,?,?)",
                       (self.product,self.independent.removesuffix("#text"),self.ref))
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.bytes(),before)
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("DELETE FROM explicit_evidence_revisions WHERE product=? AND revision=?",
                       (self.product,self.independent.removesuffix("#text")))
        successor=self.ingest(b"Same-source successor.\n",self.ref)
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("INSERT INTO explicit_evidence_revisions VALUES (?,?,?)",
                       (self.product,self.ref.removesuffix("#text"),successor))
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.bytes(),before)

    def test_chain_limit_and_missing_lineage_are_unknown(self):
        ref=self.ref
        for i in range(9):ref=self.ingest(f"Revision {i}.\n".encode(),ref)
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.bytes(),before)
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("DROP TABLE explicit_evidence_revisions")
        before=self.bytes()
        self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.bytes(),before)

    def test_changed_link_between_snapshots_refused(self):
        middle=self.ingest(b"Middle.\n",self.ref)
        original=self.owner._historical_decision
        calls=0
        def changed(*args):
            nonlocal calls
            calls+=1
            # External disposable evidence change after the first coherent
            # snapshot has closed, but before the fresh source recheck.
            if calls==2:self.ingest(b"Later.\n",middle)
            return original(*args)
        protected={k:v for k,v in self.bytes().items() if k!="evidence-v1.sqlite3"}
        with patch.object(self.owner,"_historical_decision",side_effect=changed):
            self.assertEqual(self.read(),{"state":"unavailable"})
        self.assertEqual(self.read()["corrections"][0]["links"],2)
        self.assertEqual({k:v for k,v in self.bytes().items() if k!="evidence-v1.sqlite3"},protected)
