"""Actual local synthetic credentialed socket; not a protected host or UI."""
import base64
import json
import os
import socket
import sqlite3
import unittest

from engine.python import protected_recipient_consent as consent
from engine.python.grant_store import Denied
from scripts import protected_recipient_authority as transport
if __package__:
    from .test_approved_passage_selection import OrdinaryApprovedPassageFixture
else:
    from test_approved_passage_selection import OrdinaryApprovedPassageFixture


class ConsentSocketDeliveryTest(OrdinaryApprovedPassageFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:self.a,self.b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        except OSError:self.skipTest("Synthetic credentialed Unix socketpair unavailable")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        try:self.peer=transport.Peer(self.a,transport.ExpectedPeer(os.getpid(),os.getuid(),os.getgid(),transport.identity(os.getpid())))
        except (OSError,Denied):self.skipTest("Synthetic peer identity unavailable")
        self.addCleanup(self.peer.close)
        self.db=sqlite3.connect(self.root/"synthetic-grants.sqlite3",isolation_level=None)
        self.addCleanup(self.db.close)
        self.key=object();self.now=10
        self.session=consent.ProtectedSession("codex","a"*32,self.owner.workspace_binding,self.owner.session)
        def resolve():
            self.peer.check()
            return self.session
        def release(session,value):
            self.assertIs(session,self.session)
            raw=json.dumps(value,sort_keys=True,separators=(",",":")).encode("ascii")
            self.peer.release(raw)
            return True
        self.control=consent.ProtectedRecipientConsent(self.owner,self.key,self.db,resolve,release,now=lambda:self.now)

    def issue(self):
        row=self.control.prepare(self.key,self.selection(),self.session,"implement_reviewed_change",5)
        return self.control.confirm(self.key,row["review_id"],"approve_selected")

    def begin(self):
        req={"reference":self.ref,"fields":list(consent.READ_FIELDS)}
        self.b.send(json.dumps(req).encode("ascii"))
        actual=self.peer.receive()
        self.assertEqual(actual,req)
        return self.control.begin_read(self.session,actual["reference"],tuple(actual["fields"]))

    def empty(self):
        self.b.setblocking(False)
        with self.assertRaises(BlockingIOError):self.b.recv(16384)
        self.b.setblocking(True)

    def test_actual_socket_release_exact_reviewed_bytes_once(self):
        self.issue()
        read=self.begin();self.assertTrue(self.control.fetch(read))
        self.empty()
        self.assertTrue(self.control.deliver(read))
        self.b.settimeout(1)
        result=json.loads(self.b.recv(16384))
        self.assertEqual(set(result),{"reference","bytes"})
        self.assertEqual(result["reference"],self.ref)
        self.assertEqual(base64.b64decode(result["bytes"]),b"Guest comments.\r\n")
        self.empty()
        with self.assertRaises(Denied):self.control.deliver(read)

    def test_actual_socket_late_revocation_withholds_bytes(self):
        issue=self.issue();read=self.begin();self.control.fetch(read)
        self.control.revoke(self.key,issue["grant_id"])
        with self.assertRaises(Denied):self.control.deliver(read)
        self.empty()
        self.assertEqual(self.db.execute("SELECT revoked,generation FROM local_grants").fetchone(),(1,2))
