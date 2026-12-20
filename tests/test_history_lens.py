from contextlib import closing
import sqlite3
import unittest

from engine.python.history_clock import Assertion, History
from engine.python.history_lens import HistoryLens, HistoryScope

EARLY = "2026-04-01T00:00:00Z"
LATE = "2026-04-09T00:00:00Z"
NOW = "2026-04-12T00:00:00Z"


def seed(db):
    recorded = EARLY
    history = History(db, clock=lambda: recorded)
    db.execute("BEGIN")
    history.append(Assertion("relay","guest","r1","all","original#text",EARLY,None,"open"))
    recorded = LATE
    history.append(Assertion("relay","guest","r2","pilot","memo#text",EARLY,None,"open",
                             document_at=EARLY,receiver="Named reviewer",received_at=LATE,supersedes="r1"))
    history.append(Assertion("relay","guest","r3","pilot","ambiguous#text",EARLY,None,"unknown"))
    history.append(Assertion("relay","guest","r4","pilot","competing#text",EARLY,None,"open"))
    history.append(Assertion("relay","guest","private","internal","private#text",EARLY,None,"open"))
    history.append(Assertion("other","guest","r2","pilot","foreign#text",EARLY,None,"open"))
    db.commit()
    return history


class HistoryLensTest(unittest.TestCase):
    def test_two_clocks_exact_late_source_correction_receipt_and_partial_replacement(self):
        with closing(sqlite3.connect(":memory:")) as db:
            history = seed(db)
            pilot = HistoryLens(history,HistoryScope("relay","guest","pilot"),allowed_revisions=("r1","r2","r3","r4","private"))
            general = HistoryLens(history,HistoryScope("relay","guest","general"),allowed_revisions=("r1","r2"))
            cutoff = pilot.snapshot(at=EARLY, known=EARLY)
            self.assertEqual([row["revision"] for row in cutoff["events"]], ["r1"])
            self.assertEqual(cutoff["applicable"][0]["citation"], "original#text")
            current = pilot.snapshot(at=NOW,known=NOW)
            self.assertEqual({row["revision"] for row in current["applicable"]}, {"r2","r4"})
            self.assertEqual([row["revision"] for row in current["unknown"]], ["r3"])
            self.assertEqual([row["revision"] for row in general.snapshot(at=NOW,known=NOW)["applicable"]], ["r1"])
            exact = pilot.exact("r2", now=NOW)["row"]
            self.assertEqual(exact["citation"], "memo#text")
            self.assertEqual(exact["document_at"], EARLY)
            self.assertEqual(exact["receipt"], {"recipient":"Named reviewer","received_at":LATE})
            later = pilot.corrections_after(cutoff=EARLY, now=NOW)
            self.assertEqual([row["revision"] for row in later["rows"]], ["r2"])
            self.assertEqual(later["rows"][0]["previous_revision"], "r1")
            self.assertEqual(pilot.snapshot(at=EARLY,known=EARLY), cutoff)
            self.assertEqual(pilot.exact("private", now=NOW), {"state":"unavailable"})
            self.assertEqual(general.exact("r2", now=NOW), {"state":"unavailable"})

    def test_denied_revision_never_suppresses_prior_or_reaches_rail_and_exact_fallback_validates(self):
        with closing(sqlite3.connect(":memory:")) as db:
            history = seed(db)
            authorized = HistoryLens(history,HistoryScope("relay","guest","pilot"),allowed_revisions=("r1",))
            visible = authorized.snapshot(at=NOW,known=NOW,limit=1)
            self.assertEqual([row["revision"] for row in visible["applicable"]], ["r1"])
            self.assertEqual([row["revision"] for row in visible["events"]], ["r1"])
            self.assertFalse(visible["truncated"])
            self.assertEqual(authorized.exact("r2",now=NOW), {"state":"unavailable"})
            self.assertFalse(authorized.corrections_after(cutoff=EARLY,now=NOW)["rows"])
            off = HistoryLens(history,HistoryScope("relay","guest","pilot"),allowed_revisions=("r1",),enabled=False)
            self.assertEqual(off.snapshot(at=NOW,known=NOW)["state"], "time_lens_disabled")
            self.assertEqual(off.exact("r1",now=NOW)["row"]["citation"], "original#text")
            self.assertEqual(off.exact("r2",now=NOW), {"state":"unavailable"})
            empty = HistoryLens(history,HistoryScope("relay","guest","pilot"),allowed_revisions=())
            self.assertFalse(empty.snapshot(at=NOW,known=NOW)["events"])
            self.assertFalse(db.in_transaction)

    def test_clock_view_does_not_mutate_authorized_revision_or_promote_receipt(self):
        with closing(sqlite3.connect(":memory:")) as db:
            history = seed(db)
            lens = HistoryLens(history,HistoryScope("relay","guest","pilot"),allowed_revisions=("r1","r2"))
            before = history.exact("relay","guest","r2")
            self.assertIsNone(lens.exact("r1",now=NOW)["row"]["receipt"])
            self.assertEqual(lens.exact("r2",now=EARLY), {"state":"unavailable"})
            self.assertEqual(lens.snapshot(at=NOW,known=NOW)["applicable"][0]["receipt"]["recipient"], "Named reviewer")
            self.assertEqual(history.exact("relay","guest","r2"), before)
