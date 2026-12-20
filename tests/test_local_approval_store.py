from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.local_approval_store import InvalidApproval, LocalApprovalStore, StaleApproval


def uid(c): return c * 32


class BaselineTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"local.sqlite"
        self.product,self.case=uid("a"),uid("b")
        ref=uid("9")+"#text"
        self.basis={"product":self.product,"draft":uid("c"),"case_id":self.case,"draft_revision":1,
                    "draft_receipt":uid("d"),"draft_digest":"e"*64,"incarnation":uid("f"),
                    "evidence_generation":"1"*64,"draft_case":{"name":"Guest access","condition":"Next invitation","outcome":"No new paid seat"},"pins":[{"source_id":uid("3"),"reference":ref,
                    "start_line":2,"end_line":2,"digest":"4"*64,"source_head":ref}]}
        self.meta={"conditions":[{"role":"guest","enrollment":"next invitation"}],
                   "outcome":"Can comment without a paid editor seat.",
                   "protections":{"state":"recorded","items":["Existing paid editors keep edit access."]},
                   "exclusions":{"state":"recorded","items":["Existing guests."]},
                   "questions":{"state":"recorded","items":["Earlier invitations still need a ruling."]},
                   "effective_from":"2027-01-01T00:00:00Z","effective_end":{"state":"open"}}
        self.now=datetime(2026,12,20,16,34,tzinfo=timezone.utc)
        self.connect()

    def connect(self):
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.store=LocalApprovalStore(self.db, principal="local-owner",
            observe=lambda *_: deepcopy(self.basis),clock=lambda:self.now)

    def count(self):
        return self.db.execute("SELECT count(*) FROM approvals").fetchone()[0]

    def stage(self, metadata=None):
        return self.store.prepare(self.product,self.case,metadata or self.meta)["review_digest"]

    def confirm(self, digest, key="1", metadata=None, choice="approve_selected"):
        return self.store.approve(self.product,self.case,choice=choice,attempt=uid(key),
            review_digest=digest,metadata=metadata or self.meta)

    def read(self, recorded="2026-12-20T16:34:00Z", effective="2027-01-02T00:00:00Z"):
        return self.store.read(self.product,self.case,recorded,effective)

    def test_explicit_commit_and_lost_reply_survive_process_connection_restart(self):
        reviewed=self.stage()
        self.assertEqual(self.count(),0)
        self.assertEqual(self.read(),{"state":"unavailable"})
        with self.assertRaises(InvalidApproval):
            self.confirm(reviewed,choice="save")
        self.assertEqual(self.count(),0)
        approved=self.confirm(reviewed)
        self.db.close()
        self.connect()
        self.assertEqual(self.store.receipt(self.product,self.case,uid("1")),approved)
        self.assertIsNone(self.store.receipt(uid("3"),self.case,uid("1")))
        self.assertEqual(self.confirm(reviewed),approved)
        view=self.read()
        self.assertEqual(view["state"],"accepted")
        self.assertEqual(view["selection"]["metadata"],self.meta)
        self.assertEqual(view["selection"]["basis"],self.basis)
        self.assertEqual(self.count(),1)

    def test_scope_or_changed_evidence_and_revoked_incarnation_prevent_approval(self):
        prepared=self.stage()
        self.basis["pins"][0]["digest"]="5"*64
        with self.assertRaises(StaleApproval):
            self.confirm(prepared)
        prepared=self.stage()
        self.basis["incarnation"]=uid("8")
        with self.assertRaises(StaleApproval):
            self.confirm(prepared)
        self.basis["case_id"]=uid("8")
        with self.assertRaises(InvalidApproval):
            self.stage()
        self.assertEqual(self.count(),0)

    def test_stale_draft_or_competing_owner_choice_and_changed_replay_refused(self):
        original=self.stage()
        self.basis["draft_revision"]=2
        with self.assertRaises(StaleApproval):
            self.confirm(original)
        reviewed=self.stage()
        self.confirm(reviewed)
        with self.assertRaises(StaleApproval):
            self.confirm(reviewed,key="2")
        changed=deepcopy(self.meta)
        changed["outcome"]="Different outcome"
        with self.assertRaises(InvalidApproval):
            self.confirm(reviewed,metadata=changed)
        self.assertEqual(self.count(),1)

    def test_corrected_evidence_invalidates_use_but_does_not_destroy_receipt(self):
        first=self.confirm(self.stage())
        self.basis["pins"][0]["source_head"]=uid("8")+"#text"
        self.assertEqual(self.read(),{"state":"needs_review"})
        self.assertEqual(self.store.receipt(self.product,self.case,uid("1")),first)
        self.assertEqual(self.count(),1)

    def test_recorded_and_effective_time_independent_and_expiry_does_not_resurrect(self):
        first=self.confirm(self.stage())
        later=deepcopy(self.meta)
        later["effective_from"]="2027-02-01T00:00:00Z"
        later["effective_end"]={"state":"at","at":"2027-03-01T00:00:00Z"}
        self.now=datetime(2026,12,21,tzinfo=timezone.utc)
        second=self.confirm(self.stage(later),key="2",metadata=later)
        self.assertEqual(self.read("2026-12-21T00:00:00Z")["receipt"],first["receipt"])
        self.assertEqual(self.read(effective="2027-02-01T00:00:00Z")["receipt"],first["receipt"])
        self.assertEqual(self.read("2026-12-21T00:00:00Z","2027-02-01T00:00:00Z")["receipt"],second["receipt"])
        self.assertEqual(self.read("2026-12-21T00:00:00Z","2027-03-01T00:00:00Z"),{"state":"not_applicable"})

    def test_transaction_abort_does_not_publish_receipt(self):
        reviewed=self.stage()
        self.db.execute("""CREATE TRIGGER deny_insert BEFORE INSERT ON approvals
                         BEGIN SELECT RAISE(ABORT,'forced'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.confirm(reviewed)
        self.assertEqual(self.count(),0)
        self.assertIsNone(self.store.receipt(self.product,self.case,uid("1")))
        self.db.execute("DROP TRIGGER deny_insert")
        self.assertEqual(self.confirm(reviewed)["version"],1)

    def test_unknown_is_not_open_or_none(self):
        unknown=deepcopy(self.meta)
        unknown["effective_end"]={"state":"unknown"}
        unknown["protections"]={"state":"unknown","items":[]}
        self.confirm(self.stage(unknown),metadata=unknown)
        self.assertEqual(self.read(),{"state":"unknown_applicability"})
        invalid=deepcopy(self.meta)
        invalid["questions"]={"state":"none","items":["Still unknown"]}
        with self.assertRaises(InvalidApproval):
            self.stage(invalid)
