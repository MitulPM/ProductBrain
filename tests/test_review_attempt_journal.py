from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.review_attempt_journal import Attempt, Pin, ReviewAttemptJournal, ReviewScope, Terminal

SCOPE = ReviewScope("local", "firline", "guest-policy", "review1", "epoch1")
PIN = Pin(1, "source-r1", "fp1", ("keep-unchanged", "include-earlier"))
ATTEMPT = Attempt("attempt1", SCOPE, PIN, "keep-unchanged")


class AttemptJournalTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "attempts.sqlite3"
        self.owner = object()
        self.answer = None
        self.journal = self.open()

    def open(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        return ReviewAttemptJournal(db, self.owner, lambda _: self.answer)

    def test_restart_keeps_original_intent_and_blocks_another_request_after_lost_reply(self):
        self.assertEqual(self.journal.reserve(self.owner, ATTEMPT), {"state":"reserved"})
        restored = self.open()
        self.assertEqual(restored.pending(self.owner, SCOPE)["attempt"]["id"], ATTEMPT.id)
        self.assertEqual(restored.lookup(self.owner, ATTEMPT), {"state":"unknown"})
        self.assertEqual(restored.reserve(self.owner, ATTEMPT), {"state":"lookup_required"})
        new = replace(ATTEMPT, id="attempt2", pin=replace(PIN, revision=2))
        self.assertEqual(restored.reserve(self.owner, new), {"state":"lookup_required"})
        next_epoch = replace(SCOPE, authorityEpoch="epoch2")
        self.assertEqual(restored.pending(self.owner, next_epoch), {"state":"locked"})
        self.assertEqual(restored.reserve(self.owner, replace(new, scope=next_epoch)), {"state":"lookup_required"})

    def test_exact_closed_no_write_is_only_terminal_that_releases_ambiguous_attempt(self):
        self.journal.reserve(self.owner, ATTEMPT)
        forged = replace(ATTEMPT, scope=replace(SCOPE, product="other"))
        self.answer = Terminal(forged, "closed_no_write")
        self.assertEqual(self.journal.lookup(self.owner, ATTEMPT), {"state":"unknown"})
        self.assertEqual(self.journal.pending(self.owner, SCOPE)["state"], "pending")
        self.answer = Terminal(ATTEMPT, "closed_no_write")
        self.assertEqual(self.journal.lookup(self.owner, ATTEMPT)["state"], "closed_no_write")
        self.assertEqual(self.journal.reserve(self.owner, ATTEMPT), {"state":"lookup_required"})
        self.assertEqual(self.journal.reserve(self.owner, replace(ATTEMPT,id="new")), {"state":"reserved"})

    def test_receipt_lookup_is_exact_idempotent_and_keeps_scope(self):
        self.journal.reserve(self.owner, ATTEMPT)
        self.answer = Terminal(ATTEMPT, "recorded", "receipt-existing")
        first = self.journal.lookup(self.owner, ATTEMPT)
        self.assertEqual(first["receipt"]["id"], "receipt-existing")
        self.answer = None
        self.assertEqual(self.open().lookup(self.owner, ATTEMPT), first)
        self.assertEqual(self.open().reserve(self.owner, replace(ATTEMPT,id="new")), {"state":"lookup_required"})
        self.assertEqual(self.journal.lookup(object(), ATTEMPT), {"state":"unknown"})
        self.assertEqual(self.journal.lookup(self.owner, replace(ATTEMPT,choice="include-earlier")), {"state":"unknown"})


if __name__ == "__main__":
    unittest.main()
