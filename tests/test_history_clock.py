from contextlib import closing
from dataclasses import replace
import sqlite3
import unittest

from engine.python.history_clock import Assertion, History

A1 = "2026-04-01T00:00:00Z"
A9 = "2026-04-09T00:00:00Z"
A12 = "2026-04-12T00:00:00Z"
BASE = Assertion("relay","comments","v1","all","source-v1#text",A1,None,"open")


class HistoryTests(unittest.TestCase):
    def test_known_and_effective_cutoffs_are_distinct_and_exact_link_remains(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            clock = iter((A1,A9,A9))
            store = History(db, clock=lambda:next(clock))
            db.execute("BEGIN IMMEDIATE")
            with db:
                store.append(BASE)
                store.append(replace(BASE, revision="v2", cohort="pilot", start=A9, supersedes="v1",
                                     citation="memo#text", document_at=A1, receiver="product-team", received_at=A9))
                store.append(replace(BASE, revision="v3", cohort="pilot", end_kind="unknown"))
            def rows(cohort, at, known):
                view = store.view("relay","comments",cohort,at=at,known=known)
                return [r["revision"] for r in view["applicable"]], [r["revision"] for r in view["unknown"]]
            self.assertEqual(rows("pilot",A12,A1), (["v1"], []))
            self.assertEqual(rows("pilot",A1,A12), (["v1"], ["v3"]))
            self.assertEqual(rows("pilot",A12,A12), (["v2"], ["v3"]))
            self.assertEqual(rows("general",A12,A12), (["v1"], []))
            record = store.exact("relay","comments","v2")
            self.assertEqual((record["document_at"],record["recorded_at"],record["received_at"]), (A1,A9,A9))
            self.assertEqual(record["citation"],"memo#text")
            self.assertIsNone(store.exact("other","comments","v2"))
            self.assertEqual(store.view("relay","comments","pilot",at=A12,known=A12,enabled=False)["state"],
                             "historical_selector_off")
            self.assertEqual(store.exact("relay","comments","v2"),record)

    def test_fixed_end_is_exclusive_and_cannot_supersede_other_cohort(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            store = History(db,clock=lambda:A1)
            db.execute("BEGIN IMMEDIATE")
            with db:
                store.append(replace(BASE,cohort="pilot",end=A9,end_kind="fixed"))
                with self.assertRaises(ValueError):
                    store.append(replace(BASE,cohort="general",revision="v2",supersedes="v1"))
            active = store.view("relay","comments","pilot",at=A1,known=A9)
            self.assertEqual(len(active["applicable"]),1)
            expired = store.view("relay","comments","pilot",at=A9,known=A9)
            self.assertEqual(expired["applicable"],[])

    def test_disposable_clock_fixture_keeps_original_evidence_and_selection(self):
        from tempfile import TemporaryDirectory
        from engine.python.history_fixture import action
        with TemporaryDirectory() as sandbox:
            self.assertEqual(action(sandbox,"import"), {"state":"unavailable"})
            self.assertEqual(action(sandbox,"reopen",enabled=True), {"state":"unavailable"})
            first = action(sandbox,"import",enabled=True)
            self.assertEqual(first["stamps"],[A1,A9,A9])
            self.assertEqual(first["earlier"],["v1"])
            self.assertEqual(first["pilot"],["v2"])
            self.assertEqual(first["general"],["v1"])
            self.assertEqual(first["unknown"],["v3"])
            self.assertEqual(first["open"],["open"])
            self.assertEqual(first["retained_selection"],["v1"]*3)
            self.assertTrue(first["exact"])
            self.assertEqual(first,action(sandbox,"reopen",enabled=True))
