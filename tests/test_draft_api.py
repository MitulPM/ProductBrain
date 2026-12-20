from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action


class DraftActionTest(unittest.TestCase):
    def test_default_identity_is_stable_and_save_ack_does_not_approve(self):
        with TemporaryDirectory(prefix="PB draft action ") as directory:
            before = action(directory, "read_draft", None)["record"]
            self.assertEqual(before["revision"], 0)
            self.assertIsNone(before["receipt"])
            self.assertEqual(action(directory, "read_draft", None)["record"], before)
            case = before["body"]["cases"][0]
            case.update(name="Invited guests", condition="New guests only", outcome=None)
            ack = action(directory, "save_draft", {"revision": 0, "body": before["body"]})
            self.assertEqual(ack["state"], "saved")
            observed = action(directory, "read_draft", None)["record"]
            self.assertEqual(observed["body"], before["body"])
            self.assertEqual(observed["receipt"], ack["receipt"])
            self.assertNotIn("approval", observed)
            self.assertEqual(action(directory, "save_draft", {"revision": 0, "body": before["body"]}),
                             {"state": "conflict", "revision": 1})
            self.assertEqual(action(directory, "read_draft", None)["record"], observed)

    def test_refuses_draft_database_symlink(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "unrelated"
            outside.write_bytes(b"unchanged")
            (root / "drafts-v1.sqlite3").symlink_to(outside)
            self.assertEqual(action(root, "read_draft", None), {"state": "unavailable"})
            self.assertEqual(outside.read_bytes(), b"unchanged")
