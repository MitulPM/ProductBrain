"""Test exact evidence with the same authority boundary as the workspace owner."""
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.grant_api import LocalAuthority


class AuthorityTests(unittest.TestCase):
    def test_agent_gets_only_exact_bytes_until_owner_revokes(self):
        with tempfile.TemporaryDirectory() as directory, closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            self.assertEqual(draft(directory, "read_draft", None)["state"], "draft")
            source = evidence(directory, "add_evidence",
                              {"caption": "private-title.md", "bytes": "YS0xDQo=", "replaces": None})
            self.assertEqual(source["state"], "added")
            authority = LocalAuthority(Path(directory), "active", db)
            grant = authority.owner_action("issue_evidence_grant", {"principal": "agent-a", "reference": source["reference"]})
            self.assertEqual(grant["state"], "issued")
            args = {"token": grant["token"], "principal": "agent-a", "product": grant["product"],
                    "operation": "read_evidence", "reference": source["reference"], "fields": ["bytes", "reference"]}
            result = {"state": "evidence", "fields": {"bytes": "YS0xDQo=", "reference": source["reference"]}}
            self.assertEqual(authority.agent_read(args), result)
            for bad in ({"product":"other-product"}, {"operation":"issue_evidence_grant"}, {"fields":["caption"]}):
                self.assertEqual(authority.agent_read({**args, **bad}), {"state":"unavailable"})
            self.assertEqual(authority.owner_action("revoke_evidence_grant", {"id":grant["id"]}), {"state":"revoked"})
            self.assertEqual(authority.agent_read(args), {"state":"unavailable"})
            self.assertNotIn(grant["token"], "\n".join(db.iterdump()))


    def test_short_fixture_lease_expires_without_changing_normal_owner_contract(self):
        with tempfile.TemporaryDirectory() as directory, closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            draft(directory, "read_draft", None)
            source = evidence(directory, "add_evidence",
                              {"caption": "scope.md", "bytes": "YS0xDQo=", "replaces": None})
            ref = source["reference"]
            clock = [100]
            authority = LocalAuthority(Path(directory), "active", db, lambda: clock[0])
            scoped = {"principal": "productbrain-mcp-v1", "reference": ref}
            op = "issue_evidence_grant"
            self.assertEqual(authority.owner_action(op, {**scoped, "fixture_expiry": True}),
                             {"state": "unavailable"})
            expired = authority.owner_action(op, scoped, fixture_expiry=True)
            normal = authority.owner_action(op, scoped)
            self.assertEqual((expired["expires"], normal["expires"]), (101, 1000))
            request = {"version": 1, "operation": "context.read", "id": "fixture", "args": {"reference": ref}}
            def authorize(grant):
                return authority.mcp_read({"request": request, "grant": grant["token"]})
            self.assertTrue(authorize(expired)["ok"])
            clock[0] = 101
            self.assertFalse(authorize(expired)["ok"])
            self.assertEqual(authorize(normal)["result"]["quote"], "a-1\r\n")


    def test_clock_failure_transport_denial_without_raw_error(self):
        with tempfile.TemporaryDirectory() as directory, closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            draft(directory,"read_draft",None)
            source=evidence(directory,"add_evidence",{"caption":"private-title.md","bytes":"YS0xDQo=","replaces":None})
            fail=[False]
            def clock():
                if fail[0]:raise OSError("private clock error")
                return 100
            authority=LocalAuthority(Path(directory),"active",db,clock)
            grant=authority.owner_action("issue_evidence_grant",{"principal":"productbrain-mcp-v1","reference":source["reference"]})
            fail[0]=True
            request={"version":1,"operation":"context.read","id":"fixture","args":{"reference":source["reference"]}}
            result=authority.mcp_read({"request":request,"grant":grant["token"]})
            self.assertFalse(result["ok"])
            self.assertNotIn("private",str(result))
            self.assertEqual(authority.owner_action("revoke_evidence_grant",{"id":grant["id"]}),{"state":"revoked"})


if __name__ == "__main__":
    unittest.main()
