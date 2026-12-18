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


if __name__ == "__main__":
    unittest.main()
