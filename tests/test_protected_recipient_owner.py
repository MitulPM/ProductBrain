from base64 import b64decode
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import os
import json
import socket
from types import SimpleNamespace
import sqlite3
import unittest

from engine.python.approval_owner import ApprovalOwner
from engine.python.evidence_store import EvidenceStore
from engine.python.grant_store import Denied
from engine.python.workspace_ipc import Identity,LocalPeerError,serve_hello
from engine.python.protected_recipient_consent import ProtectedSession
from engine.python.protected_recipient_owner import ProtectedRecipientOwner,review_without_recipient
try:
    from .test_approved_passage_selection import OrdinaryApprovedPassageFixture
except ImportError:
    from test_approved_passage_selection import OrdinaryApprovedPassageFixture


class OwnerBoundaryTests(OrdinaryApprovedPassageFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
        self.addCleanup(os.close,fd)
        # Match actual normal workspace_service's pinned descriptor root.
        self.owner=ApprovalOwner(Path(f"/proc/self/fd/{fd}"),workspace_identity="1:1",
                                 session="9"*32,clock=self.clock)
        self.db=sqlite3.connect(":memory:",isolation_level=None);self.addCleanup(self.db.close)
        self.now=10;self.sent=[]
        self.session=ProtectedSession("codex","a"*32,self.owner.workspace_binding,self.owner.session)
        self.live=self.session
        self.bridge=ProtectedRecipientOwner(self.owner,self.db,lambda:self.live,
            lambda session,row:self.sent.append((session,row)) is None,now=lambda:self.now)
        self.payload={"product":self.product,"case_id":self.case,"receipt":self.receipt,"version":self.version,
                      "reference":self.ref,"start_line":2,"end_line":2,"purpose":"implement_reviewed_change","ttl_seconds":5}
        self.packet={"operation":"read_evidence","product":self.product,"reference":self.ref,
                     "fields":["bytes","reference"]}

    def issue(self):
        review=self.bridge.action("review_protected_passage",self.payload)
        self.assertEqual(review["state"],"review_required")
        return self.bridge.action("confirm_protected_passage",{"review_id":review["review_id"],"choice":"approve_selected"})

    def test_no_verified_session_no_review_or_journal(self):
        self.live=None
        self.assertEqual(self.bridge.action("review_protected_passage",self.payload),{"state":"unavailable"})
        self.assertEqual(self.db.execute("SELECT name FROM sqlite_master").fetchall(),[])
        with self.assertRaises(Denied):self.bridge.receive(self.session,self.packet)

    def test_blocked_ordinary_owner_review_has_no_authority(self):
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        reply=review_without_recipient(self.owner,self.payload)
        self.assertEqual(reply,{"state":"recipient_unavailable","recipient":None,
            **self.payload,"digest":self.selection().digest,"fields":["bytes","reference"]})
        self.assertNotIn("review_id",reply)
        self.assertNotIn("grant_id",reply)
        self.assertNotIn("token",reply)
        self.assertNotIn("bytes",reply)
        self.assertEqual(self.bridge.action("confirm_protected_passage",
            {"review_id":"a"*32,"choice":"approve_selected"}),{"state":"unavailable"})
        self.assertEqual(self.db.execute("SELECT name FROM sqlite_master").fetchall(),[])
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")},before)
        for bad in ({"product":"f"*32},{"case_id":"f"*32},{"receipt":"f"*32},
                    {"version":self.version+1},{"start_line":1},{"end_line":3},
                    {"reference":self.other},{"purpose":[]},{"ttl_seconds":True},
                    {"ttl_seconds":901},{"principal":"spoof"},{"fields":["caption"]},
                    {"recipient":"codex"},{"review_id":"a"*32}):
            self.assertEqual(review_without_recipient(self.owner,{**self.payload,**bad}),
                             {"state":"unavailable"})
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Correction",b"Changed.\n",self.ref)
        self.assertEqual(review_without_recipient(self.owner,self.payload),{"state":"unavailable"})

    def test_real_framed_owner_review_requires_exact_authenticated_envelope(self):
        identity=Identity("1:1",self.owner.session,os.getpid())
        key="b"*32
        baseline={"version":1,"workspace":identity.workspace,"incarnation":identity.incarnation,
                  "operation":"review_protected_passage","nonce":"c"*32,"key":key,"value":self.payload}
        calls=[]
        def owner_dispatch(name,payload):
            calls.append(name)
            return review_without_recipient(self.owner,payload)
        def exchange(packet,allowed):
            client,server=socket.socketpair()
            with client,server:
                client.settimeout(2)
                client.sendall(json.dumps(packet).encode()+b"\n")
                listener=SimpleNamespace(accept=lambda:(server,None))
                if not allowed:
                    with self.assertRaises(LocalPeerError):
                        serve_hello(listener,identity,key,owner_dispatch)
                    self.assertEqual(client.recv(8192),b"")
                    return
                serve_hello(listener,identity,key,owner_dispatch)
                raw=b""
                while part:=client.recv(8192):raw+=part
                return json.loads(raw)
        for wrong in ({**baseline,"key":"e"*32},{**baseline,"incarnation":"e"*32},
                      {**baseline,"operation":"confirm_protected_passage"},
                      {**baseline,"operation":"revoke_protected_passage"},
                      {k:v for k,v in baseline.items() if k!="key"}):
            exchange(wrong,False)
        self.assertEqual(calls,[])
        response=exchange(baseline,True)
        self.assertEqual(response["operation"],"review_protected_passage_result")
        self.assertEqual(response["value"],review_without_recipient(self.owner,self.payload))
        self.assertEqual(calls,["review_protected_passage"])

    def test_exact_owner_payload_and_transport_scope(self):
        for extra in ("principal","fields","session_id","token"):
            self.assertEqual(self.bridge.action("review_protected_passage",{**self.payload,extra:"spoof"}),{"state":"unavailable"})
        issue=self.issue();self.assertEqual(issue["state"],"issued")
        self.assertNotIn("token",issue)
        for bad in ({**self.packet,"product":"f"*32},{**self.packet,"reference":self.other},
                    {**self.packet,"fields":["bytes","reference","caption"]},{**self.packet,"token":"fake"}):
            with self.assertRaises(Denied):self.bridge.receive(self.session,bad)
        handle=self.bridge.receive(self.session,self.packet)
        self.assertEqual(type(handle),object)
        self.bridge.fetch(handle);self.assertEqual(self.sent,[])
        self.bridge.deliver(handle)
        self.assertEqual(b64decode(self.sent[0][1]["bytes"]),b"Guest comments.\r\n")
        self.assertEqual(set(self.sent[0][1]),{"reference","bytes"})

    def test_actual_correction_retires_queued_grant(self):
        issue=self.issue();handle=self.bridge.receive(self.session,self.packet)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.product,"Correction",b"Changed.\n",self.ref)
        self.assertFalse(self.bridge.authority_changed())
        self.assertEqual(self.db.execute("SELECT generation,revoked FROM local_grants").fetchone(),(2,1))
        with self.assertRaises(Denied):self.bridge.fetch(handle)
        self.assertEqual(self.sent,[])

    def test_loss_and_owner_shutdown_deny_inflight(self):
        self.issue();handle=self.bridge.receive(self.session,self.packet);self.bridge.fetch(handle)
        self.live=replace(self.session)
        self.assertFalse(self.bridge.authority_changed())
        with self.assertRaises(Denied):self.bridge.deliver(handle)
        self.live=self.session;self.issue();handle=self.bridge.receive(self.session,self.packet);self.bridge.fetch(handle)
        self.bridge.close()
        with self.assertRaises(Denied):self.bridge.deliver(handle)
        self.assertEqual(self.sent,[])
        self.assertEqual(self.db.execute("SELECT generation,revoked FROM local_grants").fetchall(),[(2,1),(2,1)])

    def test_expiry_owner_tick_retires_before_fetch(self):
        self.issue();handle=self.bridge.receive(self.session,self.packet);self.now+=5
        self.assertFalse(self.bridge.authority_changed())
        with self.assertRaises(Denied):self.bridge.fetch(handle)
        self.assertEqual(self.sent,[])
