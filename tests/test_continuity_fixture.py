import tempfile
import unittest

from engine.python.continuity_fixture import prepare, restore


class ContinuityTests(unittest.TestCase):
    def test_reopens_same_scope_and_recovers_draft_after_failed_write(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(restore(root),{"state":"unavailable"})
            initial = prepare(root)
            self.assertEqual(initial,{"state":"continuity_ready","old":1,"new":2})
            result = restore(root)
            self.assertEqual(result.pop("state"),"continuity_reopened")
            self.assertTrue(all(result.values()),result)
