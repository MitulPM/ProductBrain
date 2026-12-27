from base64 import b64decode
from contextlib import closing
from dataclasses import replace
import sqlite3
import unittest

from engine.python import protected_recipient_consent as consent
from engine.python.grant_store import Denied
from engine.python.evidence_store import EvidenceStore
if __package__:
    from .test_approved_passage_selection import OrdinaryApprovedPassageFixture
else:
    from test_approved_passage_selection import OrdinaryApprovedPassageFixture


class ConsentTests(OrdinaryApprovedPassageFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.key=object();self.now=10;self.released=[]
        self.db=sqlite3.connect(":memory:",isolation_level=None);self.addCleanup(self.db.close)
        self.session=consent.ProtectedSession("codex","a"*32,self.owner.workspace_binding,self.owner.session)
        self.live=self.session
        self.control=consent.ProtectedRecipientConsent(self.owner,self.key,self.db,
            lambda:self.live,lambda session,value:self.released.append((session,value)) is None,now=lambda:self.now)

    def prepare(self):
        return self.control.prepare(self.key,self.selection(),self.session,"implement_reviewed_change",5)
    def issue(self):
        row=self.prepare()
        return self.control.confirm(self.key,row["review_id"],"approve_selected")
    def begin(self):
        return self.control.begin_read(self.session,self.ref,consent.READ_FIELDS)

    def test_explicit_review_only_and_exact_final_projection(self):
        row=self.prepare()
        self.assertNotIn("token",row);self.assertNotIn("bytes",row.keys())
        self.assertEqual(self.db.execute("SELECT name FROM sqlite_master").fetchall(),[])
        with self.assertRaises(Denied):self.begin()
        issue=self.control.confirm(self.key,row["review_id"],"approve_selected")
        self.assertNotIn("token",issue)
        with self.assertRaises(Denied):self.control.confirm(self.key,row["review_id"],"approve_selected")
        read=self.begin();self.assertTrue(self.control.fetch(read));self.assertEqual(self.released,[])
        self.assertTrue(self.control.deliver(read))
        self.assertEqual(self.released[0][0],self.session)
        self.assertEqual(b64decode(self.released[0][1]["bytes"]),b"Guest comments.\r\n")
        self.assertEqual(set(self.released[0][1]),{"bytes","reference"})
        with self.assertRaises(Denied):self.control.deliver(read)

    def test_prepare_decline_stale_session_and_review_timeout(self):
        row=self.prepare()
        self.assertEqual(self.control.confirm(self.key,row["review_id"],"decline"),{"state":"declined"})
        row=self.prepare();self.live=replace(self.session)
        with self.assertRaises(Denied):self.control.confirm(self.key,row["review_id"],"approve_selected")
        self.live=self.session;row=self.prepare();self.now+=consent.REVIEW_TTL
        with self.assertRaises(Denied):self.control.confirm(self.key,row["review_id"],"approve_selected")
        self.assertEqual(self.db.execute("SELECT name FROM sqlite_master").fetchall(),[])

    def test_wrong_owner_scope_and_revocation_before_fetch(self):
        with self.assertRaises(Denied):self.control.prepare(object(),self.selection(),self.session,"implement_reviewed_change",5)
        issue=self.issue()
        with self.assertRaises(Denied):self.control.begin_read(self.session,self.other,consent.READ_FIELDS)
        with self.assertRaises(Denied):self.control.begin_read(self.session,self.ref,("reference","bytes","caption"))
        read=self.begin();self.control.revoke(self.key,issue["grant_id"])
        with self.assertRaises(Denied):self.control.fetch(read)
        self.assertEqual(self.db.execute("SELECT generation,revoked FROM local_grants").fetchone(),(2,1))
        self.assertEqual(self.released,[])

    def test_inflight_revoke_or_expiry_or_correction_never_deliver(self):
        issue=self.issue();read=self.begin();self.control.fetch(read)
        self.control.revoke(self.key,issue["grant_id"])
        with self.assertRaises(Denied):self.control.deliver(read)
        issue=self.issue();read=self.begin();self.control.fetch(read);self.now+=5
        with self.assertRaises(Denied):self.control.deliver(read)
        self.control.revoke(self.key,issue["grant_id"])
        self.issue();read=self.begin();self.control.fetch(read)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Correction",b"Changed.\n",self.ref)
        with self.assertRaises(Denied):self.control.deliver(read)
        self.assertEqual(self.released,[])

    def test_same_label_different_session_and_clock_reversal_denied(self):
        self.issue();read=self.begin();self.control.fetch(read)
        self.live=replace(self.session)
        with self.assertRaises(Denied):self.control.deliver(read)
        self.assertEqual(self.released,[])
        self.live=self.session;self.now=9
        with self.assertRaises(Denied):self.begin()
