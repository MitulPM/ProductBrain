"""Disposable local integration boundary; not a protected recipient or real Codex."""
import json
import os
import socket
import sqlite3
import unittest
from hashlib import sha256

from engine.python.grant_store import Denied
from engine.python.protected_recipient_consent import ProtectedSession
from engine.python.protected_recipient_owner import ProtectedRecipientOwner,prepare_mcp_boundary
from engine.python import protected_mcp_wire as wire
from scripts import protected_recipient_authority as transport
from scripts.b1_guest_suspend import protected_recipient_mcp_helper as helper
try:
    from .test_approved_passage_selection import OrdinaryApprovedPassageFixture
except ImportError:
    from test_approved_passage_selection import OrdinaryApprovedPassageFixture


class OwnerMcpBoundary(OrdinaryApprovedPassageFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        # Same-process synthetic credentialed socketpair exercises the
        # actual transport/parser, explicitly NOT independently isolated UID.
        self.a,self.b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.peer=transport.Peer(self.a,transport.ExpectedPeer(os.getpid(),os.getuid(),os.getgid(),transport.identity(os.getpid())))
        self.addCleanup(self.peer.close)
        self.db=sqlite3.connect(":memory:",isolation_level=None);self.addCleanup(self.db.close)
        self.now=10;self.deliveries=0
        self.session=ProtectedSession("codex","a"*32,self.owner.workspace_binding,self.owner.session)
        self.live=self.session
        def resolve():
            self.peer.check()
            return self.live
        def send(session,raw):
            self.assertIs(session,self.session)
            self.peer.release(raw);self.deliveries+=1;return True
        raw,release=prepare_mcp_boundary(self.owner,self.selection(),self.session,send)
        self.binding=wire.parse_binding(raw,sha256(raw).hexdigest(),self.session.session_id)
        self.bridge=ProtectedRecipientOwner(self.owner,self.db,resolve,release,now=lambda:self.now)
        self.payload={"product":self.product,"case_id":self.case,"receipt":self.receipt,"version":self.version,
                      "reference":self.ref,"start_line":2,"end_line":2,"purpose":"implement_reviewed_change","ttl_seconds":5}
        self.before=self.journals()

    def journals(self):
        return {p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}

    def issue(self):
        review=self.bridge.action("review_protected_passage",self.payload)
        self.assertEqual(review["state"],"review_required")
        grant=self.bridge.action("confirm_protected_passage",{"review_id":review["review_id"],"choice":"approve_selected"})
        self.assertEqual(grant["state"],"issued");self.assertNotIn("token",grant)
        return grant

    def receive(self,reference=None,*,mutate=lambda p:p):
        ref=self.ref if reference is None else reference
        raw=wire.request(self.binding,ref);self.assertIsNotNone(raw)
        packet=mutate(json.loads(raw))
        self.b.send(json.dumps(packet).encode("ascii"))
        return self.bridge.receive(self.session,self.peer.receive())

    def empty(self):
        self.b.setblocking(False)
        with self.assertRaises(BlockingIOError):self.b.recv(16384)
        self.b.setblocking(True)

    def test_actual_owner_atomic_mcp_shape_and_replay_denied(self):
        self.issue();handle=self.receive();self.bridge.fetch(handle);self.empty()
        self.assertTrue(self.bridge.deliver(handle))
        self.b.settimeout(1)
        raw=self.b.recv(16384)
        self.assertEqual(helper.response(raw,self.ref),{"reference":self.ref,"quote":"Guest comments.\r\n"})
        self.assertEqual(self.deliveries,1)
        with self.assertRaises(Denied):self.bridge.deliver(handle)
        self.empty();self.assertEqual(self.journals(),self.before)

    def test_wrong_product_extra_fields_and_queued_revocation_no_bytes(self):
        grant=self.issue()
        for mutate in (lambda p:{**p,"product":"f"*32},lambda p:{**p,"fields":["bytes","reference","caption"]},
                       lambda p:{**p,"operation":"issue_evidence_grant"}):
            with self.assertRaises(Denied):self.receive(mutate=mutate)
            self.empty()
        with self.assertRaises(Denied):self.receive(self.other)
        handle=self.receive()
        self.assertEqual(self.bridge.action("revoke_protected_passage",{"grant_id":grant["grant_id"]}),{"state":"revoked"})
        with self.assertRaises(Denied):self.bridge.fetch(handle)
        self.empty();self.assertEqual(self.deliveries,0);self.assertEqual(self.journals(),self.before)

    def test_inflight_revocation_withholds_exact_mcp_reply(self):
        grant=self.issue();handle=self.receive();self.bridge.fetch(handle);self.empty()
        self.bridge.action("revoke_protected_passage",{"grant_id":grant["grant_id"]})
        with self.assertRaises(Denied):self.bridge.deliver(handle)
        self.empty();self.assertEqual(self.deliveries,0);self.assertEqual(self.journals(),self.before)

    def test_immutable_admitted_binding_rejects_forgery_and_session_substitution(self):
        raw=wire.binding_bytes(self.binding)
        expected=sha256(raw).hexdigest()
        with self.assertRaises(ValueError):wire.parse_binding(raw,expected,"f"*32)
        with self.assertRaises(ValueError):wire.parse_binding(raw,expected,object())
        changed=wire.canonical({"product":"f"*32,"session_id":self.session.session_id})
        with self.assertRaises(ValueError):wire.parse_binding(changed,expected,self.session.session_id)
        extra=wire.canonical({"product":self.product,"session_id":self.session.session_id,"token":"fake"})
        with self.assertRaises(ValueError):wire.parse_binding(extra,sha256(extra).hexdigest(),self.session.session_id)
        with self.assertRaises(ValueError):wire.parse_binding(raw+b" ",sha256(raw+b" ").hexdigest(),self.session.session_id)
        self.assertEqual(json.loads(wire.request(self.binding,self.ref))["product"],self.product)
        with self.assertRaises(ValueError):wire.request(self.binding,"../../foreign")

    def test_wire_rejects_extra_wrong_digest_and_overlimit_without_truncation(self):
        import base64
        data=b"Guest comments.\r\n"
        selection=self.selection();digest=selection.digest
        self.assertEqual(digest,sha256(data).hexdigest())
        good={"reference":self.ref,"bytes":base64.b64encode(data).decode("ascii")}
        result=wire.encode_passage(good,self.ref,digest)
        self.assertEqual(helper.response(result,self.ref),{"reference":self.ref,"quote":data.decode()})
        for invalid in ({**good,"title":"private"},{**good,"reference":self.other},
                        {**good,"bytes":base64.b64encode(b"changed").decode()}):
            with self.assertRaises(ValueError):wire.encode_passage(invalid,self.ref,digest)
        large=b"x"*8193
        with self.assertRaises(ValueError):wire.encode_passage(
            {"reference":self.ref,"bytes":base64.b64encode(large).decode()},self.ref,sha256(large).hexdigest())
        with self.assertRaises(Denied):prepare_mcp_boundary(self.owner,self.selection(),
            ProtectedSession("codex","a"*32,self.owner.workspace_binding,"f"*32),lambda *_:True)
