from dataclasses import replace
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.attention_queue import AttentionQueue, Candidate, Source
from engine.python.attention_fixture import read_unchecked, replay


INVITE = Source("invitation-policy", "r3", "guest-comment-clause")
BILLING = Source("billing-record", "r2", "renewal-date")
PROVIDER = Source("provider-note", "r9", "permission-limit")
QUESTION = Candidate("earlier-invitations", 1, "Review earlier invitations?", 2,
                     ("guest-rollout",), (INVITE,))
BLOCKER = Candidate("renewal", 1, "Verify the renewal date?", 3,
                    ("invoice", "billing-release"), (BILLING,))


class AttentionQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.owner = object()
        self.visible = {INVITE, BILLING, PROVIDER}
        self.db = sqlite3.connect(self.temp.name + "/home.sqlite")
        self.addCleanup(self.db.close)
        self.queue = self.open(self.db)

    def open(self, db, scope=("firline", "owner")):
        return AttentionQueue(db, scope, self.owner, coverage_max_age=60, visible=self.visible.__contains__)

    def scan(self, seq, time, *candidates, status="verified"):
        return self.queue.scan(self.owner, sequence=seq, now=time, status=status, candidates=candidates)

    def test_fixture_three_duplicates_distinct_blocker_and_material_reactivation(self):
        self.scan(1, 100, QUESTION, QUESTION, replace(QUESTION, sources=(PROVIDER,)), BLOCKER)
        view = self.queue.view(now=100)
        self.assertEqual([r["cause"] for r in view["work"]], ["renewal", "earlier-invitations"])
        self.assertEqual(view["work"][1]["sources"],
                         [vars(INVITE), vars(PROVIDER)])
        self.assertTrue(self.queue.defer(self.owner, QUESTION.cause, 1, now=101,
                                         until=150, note="Revisit after partner review."))
        self.scan(2, 105, QUESTION, QUESTION, QUESTION, BLOCKER)
        view = self.queue.view(now=105)
        self.assertEqual(len(view["work"]), 1)
        self.assertEqual(len(view["deferred"]), 1)
        self.assertEqual(view["deferred"][0]["first_seen"], 100)

        changed = replace(QUESTION, revision=2, question="Should new access cover earlier invitations?")
        self.scan(3, 110, changed, changed, changed, BLOCKER)
        view = self.queue.view(now=110)
        self.assertEqual(len(view["work"]), 2)
        self.assertEqual(view["deferred"], [])
        reopened = [r for r in view["work"] if r.get("reactivated") == "material_change"]
        self.assertEqual(len(reopened), 1)
        self.assertEqual(reopened[0]["previous_deferral"],
                         {"revision": 1, "recorded": 101, "until": 150, "note": "Revisit after partner review."})

    def test_recovers_persisted_work_and_deferral_after_reopening_database(self):
        self.scan(1, 100, QUESTION, BLOCKER)
        self.queue.defer(self.owner, QUESTION.cause, 1, now=101, until=120, note="Read the updated notes.")
        self.scan(2, 105, status="partial")
        db = sqlite3.connect(self.temp.name + "/home.sqlite")
        self.addCleanup(db.close)
        reopened = self.open(db)
        view = reopened.view(now=106)
        self.assertFalse(view["quiet"])
        self.assertEqual(view["coverage"], "partial")
        self.assertEqual(view["last_verified"], 100)
        self.assertEqual([r["cause"] for r in view["work"]], [BLOCKER.cause])
        self.assertEqual([r["cause"] for r in view["deferred"]], [QUESTION.cause])
        after = reopened.view(now=120)
        self.assertEqual(after["work"][1].get("reactivated"), "review_date")
        self.assertEqual(after["work"][1]["previous_deferral"]["until"], 120)

    def test_sync_does_not_bump_age_or_urgency_and_order_is_deterministic(self):
        same_rank = replace(QUESTION, cause="older")
        younger = replace(QUESTION, cause="younger")
        multiple = replace(QUESTION, cause="multiple", blocked=("one", "two"))
        self.scan(1, 100, same_rank, BLOCKER)
        self.scan(2, 110, younger, same_rank, BLOCKER, multiple)
        self.scan(3, 115, replace(younger, blocked=("guest-rollout", "new-dup")), multiple, BLOCKER, same_rank)
        ranked = self.queue.view(now=115)["work"]
        self.assertEqual([r["cause"] for r in ranked], ["renewal", "multiple", "older", "younger"])
        self.assertEqual([r["first_seen"] for r in ranked], [100, 110, 100, 110])
        self.assertEqual(ranked[-1]["blocked"], ["guest-rollout"])

    def test_failed_late_and_stale_scans_cannot_present_quiet(self):
        self.assertFalse(self.queue.view(now=100)["quiet"])
        self.scan(1, 100)
        self.assertTrue(self.queue.view(now=100)["quiet"])
        self.scan(3, 101, status="failed")
        self.assertFalse(self.scan(2, 102))
        self.assertEqual(self.queue.view(now=102)["coverage"], "failed")
        self.assertFalse(self.queue.view(now=102)["quiet"])
        self.scan(4, 103)
        self.assertTrue(self.queue.view(now=103)["quiet"])
        self.assertFalse(self.queue.view(now=164)["quiet"])

    def test_rejects_conflicting_same_revision_without_losing_fallback(self):
        self.scan(1, 100, QUESTION)
        with self.assertRaises(ValueError):
            self.scan(2, 101, QUESTION, replace(QUESTION, consequence=3))
        view = self.queue.view(now=101)
        self.assertEqual(view["coverage"], "failed")
        self.assertEqual(view["work"][0]["consequence"], 2)
        self.assertEqual(view["last_verified"], 100)
        self.scan(3, 104, replace(QUESTION, revision=2))
        with self.assertRaises(ValueError):
            self.scan(4, 106, QUESTION)
        self.assertEqual(self.queue.view(now=106)["work"][0]["revision"], 2)

    def test_scope_authority_and_revocation(self):
        self.scan(1, 100, QUESTION)
        for scope in (("other-project", "owner"), ("firline", "collaborator")):
            self.assertEqual(self.open(self.db, scope).view(now=100)["work"], [])
        with self.assertRaises(ValueError):
            self.queue.defer(object(), QUESTION.cause, 1, now=101, note="Not an owner.")
        self.visible.remove(INVITE)
        view = self.queue.view(now=102)
        self.assertEqual(view["work"], [])
        self.assertEqual(view["coverage"], "partial")
        self.assertFalse(view["quiet"])
        with self.assertRaises(ValueError):
            self.queue.defer(self.owner, QUESTION.cause, 1, now=102, note="Cannot see.")
        with self.assertRaises(ValueError):
            self.scan(2, 103, QUESTION)
        self.assertFalse(self.queue.view(now=103)["quiet"])

    def test_condition_only_deferral_remains_on_repeat_then_reopens(self):
        self.scan(1, 100, QUESTION)
        self.assertTrue(self.queue.defer(self.owner, QUESTION.cause, 1, now=101, note="Policy change only."))
        self.assertFalse(self.queue.defer(self.owner, QUESTION.cause, 1, now=102, note="Policy change only."))
        self.scan(2, 103, QUESTION)
        self.assertEqual(self.queue.view(now=200)["work"], [])
        self.scan(3, 201, replace(QUESTION, revision=2))
        with self.assertRaises(ValueError):
            self.queue.defer(self.owner, QUESTION.cause, 1, now=202, note="Stale action.")
        self.assertEqual(self.queue.view(now=202)["work"][0]["reactivated"], "material_change")


    def test_disposable_owner_fixture_roundtrip_and_ordinary_coverage_unknown(self):
        ordinary = read_unchecked()
        self.assertEqual(ordinary["state"], "attention")
        self.assertEqual(ordinary["view"]["coverage"], "not_checked")
        self.assertFalse(ordinary["view"]["quiet"])
        steps = {}
        for action in ("seed", "defer", "repeat", "change", "fail"):
            reply = replay(self.temp.name, {"action":action})
            self.assertEqual(reply["state"], "attention_fixture")
            steps[action] = reply["view"]
        self.assertEqual(len(steps["seed"]["work"]), 2)
        self.assertEqual(steps["defer"]["work"], steps["repeat"]["work"])
        self.assertEqual(steps["defer"]["deferred"], steps["repeat"]["deferred"])
        self.assertEqual(steps["change"]["work"], steps["fail"]["work"])
        self.assertFalse(steps["fail"]["quiet"])
        self.assertEqual(steps["fail"]["coverage"], "failed")
        self.assertEqual(read_unchecked(), ordinary)
        self.assertEqual(replay(self.temp.name, {"action":"seed","injected":"not allowed"}),
                         {"state": "unavailable"})


if __name__ == "__main__":
    unittest.main()
