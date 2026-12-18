from pathlib import Path
import tempfile
import unittest

from engine.python.draft_api import action as draft
from engine.python.overview_api import action


class OverviewAPITest(unittest.TestCase):
    def test_read_does_not_create_state_and_fictional_scope_is_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            view = {"scope":"current", "request":"a"*32}
            self.assertEqual(action(folder, view), {"state":"unavailable"})
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertEqual(action(folder, {**view, "scope":"fixture-b"}), {"state":"unavailable"})
            draft(folder, "read_draft", None)
            outcome = action(folder, view)
            self.assertEqual(outcome["state"], "overview")
            self.assertIsNone(outcome["focus"])
            self.assertTrue(all(not rows for rows in outcome["dimensions"].values()))

    def test_synthetic_permission_is_explicit_and_each_reply_is_scoped(self):
        with tempfile.TemporaryDirectory() as folder:
            a = action(folder, {"scope":"fixture-a", "request":"a"*32}, is_fixture=True)
            b = action(folder, {"scope":"fixture-b", "request":"b"*32}, is_fixture=True)
            self.assertEqual(a["request"], "a"*32)
            self.assertEqual(b["request"], "b"*32)
            self.assertEqual(a["product"], "fixture-a")
            self.assertEqual(b["product"], "fixture-b")
            self.assertFalse(b["dimensions"]["evidence"])
            self.assertFalse(a["dimensions"]["behavior"])
            self.assertEqual(list(Path(folder).iterdir()), [])
