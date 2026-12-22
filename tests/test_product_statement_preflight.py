from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.overview_api import action as overview
from engine.python import product_statement_preflight as preflight


class StatementPreflight(TestCase):
    def seed(self,root,owner_root=None):
        product=draft(root,"read_draft",None)["record"]["product"]
        contents=b"Purpose: help teams keep decisions reviewable.\r\nGoal: reduce time to clear a decision.\r\n"
        ref=evidence(root,"add_evidence",{"caption":"Intent.md","bytes":b64encode(contents).decode(),"replaces":None})["reference"]
        passage=evidence(root,"read_evidence",{"reference":ref,"start_line":1,"end_line":1})["passage"]
        owner=ApprovalOwner(owner_root or root,workspace_identity="1:1",session="3"*32)
        query={"scope":"product-statement-candidate","request":"a"*32,"product":product,"category":"purpose",
               "locator":{"reference":ref,"source_id":passage["source_id"],"start_line":1,"end_line":1},
               "reason":"Review exact retained product intent.","effective_from":"2026-12-20T17:00:00Z"}
        return owner,query,contents

    def test_exact_purpose_goal_reopen_no_approval_or_measurement(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            owner,q,contents=self.seed(root)
            before={p.name:p.read_bytes() for p in root.iterdir()}
            first=overview(str(root),q,approval_owner=owner)
            self.assertEqual(first["state"],"statement_candidate")
            self.assertEqual(first["citation"]["quote"].encode(),contents.splitlines(keepends=True)[0])
            self.assertEqual(first["citation"]["digest"],sha256(contents.splitlines(keepends=True)[0]).hexdigest())
            self.assertEqual(first["citation"]["revision_digest"],sha256(contents).hexdigest())
            q2={**q,"request":"b"*32,"category":"goal","locator":{**q["locator"],"start_line":2,"end_line":2}}
            second=overview(root,q2,approval_owner=owner)
            self.assertEqual(second["category"],"goal")
            self.assertEqual(second["citation"]["quote"].encode(),contents.splitlines(keepends=True)[1])
            for result in (first,second):
                self.assertEqual((result["approval"],result["can_approve"],result["measured_outcome"]),("not_recorded",False,"not_checked"))
                self.assertNotIn("receipt",result)
            reopened=ApprovalOwner(root,workspace_identity="1:1",session="4"*32)
            self.assertEqual(overview(root,q2,approval_owner=reopened),second)
            summary=overview(root,{"scope":"current-case-understanding","request":"c"*32},approval_owner=owner)
            self.assertEqual((summary["purpose"],summary["goals"]),("not_recorded_in_view","not_recorded_in_view"))
            self.assertEqual({p.name:p.read_bytes() for p in root.iterdir()},before)

    def test_wrong_product_source_range_category_owner_and_correction_fail_closed(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            owner,q,_=self.seed(root)
            for candidate,authority in ((q,None),({**q,"product":"f"*32},owner),
                    ({**q,"category":"measured"},owner),({**q,"choice":"approve"},owner),
                    ({**q,"locator":{**q["locator"],"source_id":"f"*32}},owner),
                    ({**q,"locator":{**q["locator"],"start_line":0}},owner),
                    ({**q,"effective_from":"today"},owner)):
                self.assertEqual(overview(root,candidate,approval_owner=authority),{"state":"unavailable"})
            actual=preflight._candidate
            def racing(*args):
                candidate=actual(*args)
                if not hasattr(racing,"corrected"):
                    racing.corrected=True
                    evidence(root,"add_evidence",{"caption":"Intent.md","bytes":b64encode(b"Changed purpose.\n").decode(),"replaces":q["locator"]["reference"]})
                return candidate
            with patch.object(preflight,"_candidate",side_effect=racing):
                self.assertEqual(overview(root,q,approval_owner=owner),{"state":"unavailable"})
            self.assertEqual(overview(root,q,approval_owner=owner),{"state":"unavailable"})
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())

    def test_descriptor_does_not_follow_replaced_workspace(self):
        from engine.python.workspace_lock import own_workspace
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owned=f"/proc/self/fd/{fd}"
                owner,q,_=self.seed(root,owned)
                root.rename(Path(directory)/"previous")
                root.mkdir(mode=0o700)
                replacement=draft(root,"read_draft",None)["record"]["product"]
                self.assertNotEqual(q["product"],replacement)
                self.assertEqual(overview(owned,q,approval_owner=owner)["state"],"statement_candidate")
                self.assertEqual(overview(root,q,approval_owner=owner),{"state":"unavailable"})

    def test_same_owner_framing_rejects_unauthenticated_quote(self):
        import socket
        from engine.python.workspace_ipc import (owner_identity, serve_hello, _base,
            _send_frame, _read_frame, MAX_DESKTOP_FRAME, LocalPeerError)
        from engine.python.workspace_lock import own_workspace

        class SinglePeer:
            def __init__(self,stream):self.stream=stream
            def accept(self):return self.stream,None

        with TemporaryDirectory() as directory:
            root=Path(directory)
            with own_workspace(root) as fd:
                owned=f"/proc/self/fd/{fd}"
                identity=owner_identity(fd)
                owner,q,_=self.seed(root,owned)
                key="d"*32
                packet={**_base(identity),"operation":"read_overview","nonce":"f"*32,"value":q}
                action=lambda name, value: overview(owned,value,approval_owner=owner)
                client,server=socket.socketpair()
                with client,server:
                    _send_frame(client,packet,MAX_DESKTOP_FRAME)
                    with self.assertRaises(LocalPeerError):
                        serve_hello(SinglePeer(server),identity,key,action)
                client,server=socket.socketpair()
                with client,server:
                    _send_frame(client,{**packet,"key":key},MAX_DESKTOP_FRAME)
                    serve_hello(SinglePeer(server),identity,key,action)
                    reply=_read_frame(client,MAX_DESKTOP_FRAME)
                    self.assertEqual(reply["operation"],"read_overview_result")
                    self.assertEqual(reply["value"]["state"],"statement_candidate")
                    self.assertFalse(reply["value"]["can_approve"])
                self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
