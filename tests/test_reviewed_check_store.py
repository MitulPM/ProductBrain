import copy
from pathlib import Path
import sqlite3
import tempfile
import unittest

from engine.python.reviewed_check_store import ReviewedCheckStore

OWNER, WORKSPACE, PRODUCT, CASE, BASELINE, ATTEMPT = (x*32 for x in "abcdef")


class ReviewedCheckStoreTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder)/"checks.sqlite3"
        self.accepted = {"state":"accepted","receipt":BASELINE,"version":1,
            "selection":{"basis":{"incarnation":WORKSPACE,"product":PRODUCT,"case_id":CASE},
                         "metadata":{"outcome":"Existing seat is protected"}}}

    def with_store(self, owner=OWNER):
        db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(db.close)
        return ReviewedCheckStore(db, owner=owner,
                                  resolve_current=lambda product, case: copy.deepcopy(self.accepted))

    def prepare(self, store, *, seats=10, comment=True):
        return store.prepare(PRODUCT, CASE, BASELINE, expected_seats=seats, expected_comment=comment)

    def approve(self, store, preview, *, choice="approve_checks", attempt=ATTEMPT, seats=10):
        return store.approve(PRODUCT, CASE, BASELINE, choice=choice, attempt=attempt,
            review_digest=preview["review_digest"], expected_comment=True, expected_seats=seats)

    def test_restart_replay_and_exact_receipt(self):
        store = self.with_store()
        preview = self.prepare(store)
        self.assertEqual(store.db.execute("SELECT count(*) FROM reviewed_checks_v1").fetchone(), (0,))
        check = self.approve(store, preview)
        reopened = self.with_store()
        self.assertEqual(self.approve(reopened, preview), check)
        self.assertEqual(reopened.read(PRODUCT, CASE, BASELINE, check.check_receipt), check)
        with self.assertRaises(ValueError):
            self.approve(reopened, preview, attempt="1"*32)
        with self.assertRaises(ValueError):
            self.approve(reopened, self.prepare(reopened,seats=11), seats=11)
        self.assertIsNone(self.with_store("0"*32).read(PRODUCT, CASE, BASELINE, check.check_receipt))

    def test_changed_approval_or_selection_cannot_reuse_preview_or_receipt(self):
        store = self.with_store()
        preview = self.prepare(store)
        check = self.approve(store, preview)
        self.accepted["selection"]["metadata"]["outcome"] = "Changed"
        with self.assertRaises(ValueError):
            self.approve(store, preview)
        self.assertIsNone(store.read(PRODUCT, CASE, BASELINE, check.check_receipt))
        self.accepted["receipt"] = "1"*32
        with self.assertRaises(ValueError):
            store.read(PRODUCT, CASE, BASELINE, check.check_receipt)
        self.accepted["state"] = "needs_review"
        with self.assertRaises(ValueError):
            self.prepare(store)

    def test_no_implicit_approval_or_inferred_number(self):
        store = self.with_store()
        for seats in (None, True, "10", -1, 1_000_000, 10.0):
            with self.subTest(seats=seats), self.assertRaises(ValueError):
                self.prepare(store, seats=seats)
        with self.assertRaises(ValueError):
            self.prepare(store, comment=1)
        with self.assertRaises(ValueError):
            self.approve(store, self.prepare(store), choice="preview_only")
        self.assertEqual(store.db.execute("SELECT count(*) FROM reviewed_checks_v1").fetchone(), (0,))
