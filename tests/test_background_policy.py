import unittest

from engine.python.background_fixture import exercise
from engine.python.background_policy import BackgroundPolicy, INTERVAL_MS


class BackgroundTests(unittest.TestCase):
    def test_fixture_default_off_sleep_offline_and_revoke(self):
        self.assertEqual(exercise(), {"state":"background_fixture", "default_off":True,
                                     "revoked_blocked":True, "wake_rechecked":True, "local_reads":1})

    def test_revocation_during_execution_cannot_mark_success(self):
        policy = BackgroundPolicy()
        policy.opt_in("source", 0)
        generation = "first"

        def grant(_):
            return generation

        def read(_):
            nonlocal generation
            generation = "changed"

        token = policy.prepare(INTERVAL_MS, grant)
        self.assertFalse(policy.dispatch(token, INTERVAL_MS, grant, read))
        self.assertIsNone(policy.status()["last"])
        self.assertTrue(policy.status()["paused"])

    def test_late_check_does_not_replay_after_resume_or_during_other_work(self):
        policy = BackgroundPolicy()
        grant = lambda _: "generation"
        policy.opt_in("source", 0)
        old = policy.prepare(INTERVAL_MS, grant)
        policy.transition("sleep")
        policy.transition("wake")
        current = policy.prepare(2 * INTERVAL_MS, grant)
        self.assertIsNotNone(current)
        self.assertIsNone(policy.prepare(2 * INTERVAL_MS, grant))
        reads = []
        self.assertFalse(policy.dispatch(old, 2 * INTERVAL_MS, grant, reads.append))
        self.assertTrue(policy.dispatch(current, 2 * INTERVAL_MS, grant, reads.append))
        self.assertEqual(reads, ["source"])
        self.assertEqual(policy.status()["next"], 3 * INTERVAL_MS)
