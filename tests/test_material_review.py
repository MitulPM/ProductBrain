import sqlite3
import unittest
from contextlib import closing

from engine.python.material_review import MaterialReview, PROTECTED, ReviewUnavailable, Work


WORK = (Work("compose-invite-rules", "earlier-invitations"),
        Work("test-invite-flow", "earlier-invitations"), Work("editor-test", None))


class ReviewTests(unittest.TestCase):
    def test_requires_live_prerequisite_and_owner_stale_basis_expires(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            owner = object()
            facts = [4, PROTECTED, True]
            gate = MaterialReview(db, owner, lambda *_: tuple(facts))
            before = gate.preview("firline", "join-policy", WORK)
            self.assertIsNone(before["default"])
            self.assertEqual(before["independent"], ["editor-test"])
            self.assertEqual(len(before["blocked"]), 2)
            with self.assertRaises(ReviewUnavailable):
                gate.confirm(object(), "firline", "join-policy", WORK, before["preview"],
                             "exclude-earlier-invitations")
            self.assertEqual(gate.confirm(owner, "firline", "join-policy", WORK, before["preview"],
                                          "leave-open"), {"state": "pending"})
            facts[0] += 1
            with self.assertRaises(ReviewUnavailable):
                gate.confirm(owner, "firline", "join-policy", WORK, before["preview"],
                             "exclude-earlier-invitations")
            facts[2] = False
            blocked = gate.preview("firline", "join-policy", WORK)
            self.assertFalse(blocked["enabled"])
            self.assertEqual(blocked["independent"], ["editor-test"])
            self.assertIsNone(gate.lookup("firline", "join-policy"))

    def test_receipt_exact_once_and_disable_preserves_pending(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            owner = object()
            live = lambda *_: (5, PROTECTED, True)
            gate = MaterialReview(db, owner, live)
            value = gate.preview("firline", "join-policy", WORK)
            with self.assertRaises(ReviewUnavailable):
                gate.confirm(owner, "firline", "join-policy", WORK[:-1] + (Work("extra", "earlier-invitations"),),
                             value["preview"], "exclude-earlier-invitations")
            disabled = MaterialReview(db, owner, live, enabled=False)
            off = disabled.preview("firline", "join-policy", WORK)
            self.assertEqual(off["blocked"], value["blocked"])
            self.assertFalse(off["enabled"])
            with self.assertRaises(ReviewUnavailable):
                disabled.confirm(owner, "firline", "join-policy", WORK, value["preview"],
                                 "exclude-earlier-invitations")
            result = gate.confirm(owner, "firline", "join-policy", WORK, value["preview"],
                                  "exclude-earlier-invitations")
            with self.assertRaises(ReviewUnavailable):
                gate.confirm(owner, "firline", "join-policy", WORK, value["preview"],
                             "include-earlier-invitations")
            saved = disabled.lookup("firline", "join-policy")
            self.assertEqual(saved["receipt"], result["receipt"])
            self.assertEqual(saved["review"], value["review"])
            self.assertEqual(saved["review"]["unchanged"], list(PROTECTED))
            self.assertEqual(db.execute("SELECT count(*) FROM material_review_receipts").fetchone()[0], 1)
