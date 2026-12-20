import sqlite3
import unittest

from engine.python.grant_reader import read
from engine.python.grant_store import GrantStore


class GrantReaderTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.owner = object()
        self.grants = GrantStore(self.db, "active", self.owner)
        self.issued = self.grants.issue(self.owner, "agent-a", "product-a", "r1#text", ["caption"], 15)
        self.request = {"token": self.issued["token"], "principal": "agent-a", "product": "product-a",
                        "operation": "read_evidence", "reference": "r1#text", "fields": ["caption"]}

    def test_denied_before_any_lookup(self):
        called = []
        def fetch(*args):
            called.append(args)
        for change in ({"product": "product-b"}, {"operation": "issue_grant"}, {"fields": ["bytes"]},
                       {"owner": True}):
            self.assertEqual(read({**self.request, **change}, self.grants, fetch), {"state":"unavailable"})
        self.assertEqual(called, [])

    def test_revocation_during_fetch_blocks_reply_and_mismatching_payload_does_not_leak(self):
        self.assertEqual(read(self.request, self.grants, lambda *_: {"reference":"r9#text", "caption":"secret"}),
                         {"state":"unavailable"})
        def finish(*_):
            self.grants.revoke(self.owner, self.issued["id"])
            return {"reference":"r1#text", "caption":"secret"}
        self.assertEqual(read(self.request, self.grants, finish), {"state":"unavailable"})

    def test_authorized_fetch_uses_exact_scope_and_projects_only_granted_fields(self):
        def fetch(product, reference):
            self.assertEqual((product, reference), ("product-a", "r1#text"))
            return {"reference": reference, "caption": "Allowed name", "bytes": "private"}
        self.assertEqual(read(self.request, self.grants, fetch),
                         {"state":"evidence", "fields":{"caption":"Allowed name"}})

    def test_queued_revocation_prevents_starting_read(self):
        original_authorize = self.grants.authorize

        def authorize_and_revoke(**request):
            lease = original_authorize(**request)
            self.grants.revoke(self.owner, self.issued["id"])
            return lease

        self.grants.authorize = authorize_and_revoke
        output = read(self.request, self.grants, lambda *_: self.fail("revoked queued read started"))
        self.assertEqual(output, {"state":"unavailable"})
