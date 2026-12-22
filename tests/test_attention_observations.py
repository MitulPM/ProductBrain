from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.attention_observations import action


class OwnerAttentionObservations(TestCase):
    def test_real_linked_evidence_observation_groups_defer_and_review(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial()
                body=empty["body"];body["cases"].append({"id":"1"*32,"name":"Invites","condition":"Prior invites","outcome":"Guest access"})
                body["active_case"]="1"*32
                saved=drafts.save(empty["product"],empty["draft"],0,body)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                es=EvidenceStore(db);ref=es.ingest(saved["product"],"Policy.md",b"Prior invites excluded.\r\n")
                blocker=es.ingest(saved["product"],"Billing.md",b"Billing unresolved.\r\n")
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32)
            serial=0
            def record(command):
                nonlocal serial
                p=action(owner,{"action":"preview","command":command})
                self.assertEqual(p["state"],"observation_preview",p)
                serial+=1
                result=action(owner,{"action":"commit","command":command,"token":p["token"],"attempt":f"{serial:032x}","choice":"record_owner_observation"})
                self.assertEqual(result["state"],"recorded",result)
                return p,result
            obs={"kind":"observe","reference":ref,"question":"Review invitations","category":"question"}
            self.assertFalse((root/"owner-attention-observations-v1.sqlite3").exists())
            for _ in range(3):record(obs)
            record({"kind":"observe","reference":blocker,"question":"Resolve billing","category":"blocker"})
            groups=action(owner,{"action":"read"})["groups"]
            self.assertEqual(len(groups),2)
            self.assertEqual(groups[0]["observations"],3)
            self.assertEqual(groups[1]["category"],"blocker")
            cause=groups[0]["cause"]
            _,defer=record({"kind":"defer","cause":cause,"reason":"Wait for policy review"})
            stable=(root/"drafts-v1.sqlite3").read_bytes()
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                formatting=EvidenceStore(db).ingest(saved["product"],"Policy.md",b"Prior invites excluded.\n",ref)
            p,_=record({"kind":"classify","cause":cause,"reference":formatting,"question":"Review invitations","classification":"formatting","reason":"Line endings only"})
            self.assertEqual([q["text"] for q in p["quotes"]],["Prior invites excluded.\r\n","Prior invites excluded.\n"])
            self.assertTrue(action(owner,{"action":"read"})["groups"][0]["deferred"])
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                material=EvidenceStore(db).ingest(saved["product"],"Policy.md",b"Prior invites included.\n",formatting)
            p,_=record({"kind":"classify","cause":cause,"reference":material,"question":"Review changed exception","classification":"material","reason":"Earlier invites now included"})
            self.assertEqual([q["text"] for q in p["quotes"]],["Prior invites excluded.\n","Prior invites included.\n"])
            owner=ApprovalOwner(root,workspace_identity="1:1",session="a"*32)
            reopened=action(owner,{"action":"read"})
            self.assertEqual(reopened["coverage"],"not_checked")
            self.assertEqual(len(reopened["groups"]),2)
            current=reopened["groups"][0]
            self.assertFalse(current["deferred"])
            self.assertEqual(current["generation"],2)
            self.assertEqual(current["question"],"Review changed exception")
            self.assertEqual(current["earlier_deferral"]["receipt"],defer["receipt"])
            self.assertEqual(current["observations"],3)
            self.assertEqual(reopened["groups"][1],groups[1])
            self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),stable)
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            self.assertEqual(action(owner,{"action":"preview","command":{"kind":"classify","cause":cause,"reference":blocker,"question":"Wrong source","classification":"material","reason":"Forbidden"}}),{"state":"unavailable"})
            wrong=ApprovalOwner(root,workspace_identity="2:2",session="a"*32)
            self.assertEqual(action(wrong,{"action":"read"})["groups"],[])
