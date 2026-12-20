from contextlib import closing
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from engine.python.draft_store import DraftStore
from engine.python.investigation import STORE, exercise, prepare


class InvestigationTests(unittest.TestCase):
    def seed(self, folder):
        with closing(DraftStore(Path(folder) / "drafts-v1.sqlite3")) as draft:
            loaded = draft.initial()
            case = loaded["body"]["active_case"]
            body = {"title": "Guest comments", "active_case": case, "cases": [
                {"id": case, "name": "Paid editor", "condition": "An existing paid editor adds a comment",
                 "outcome": "Only their existing rights stay in effect."},
                {"id": "f"*32, "name": "Private other case", "condition": "BILLING 888", "outcome": "Omit."},
            ]}
            receipt = draft.save(loaded["product"], loaded["draft"], 0, body)
        return {"product": loaded["product"], "draft": loaded["draft"], "revision": receipt["revision"],
                "case": case}, body

    def test_local_prepare_is_repeatable_and_one_case_only(self):
        with TemporaryDirectory() as folder:
            selection, _ = self.seed(folder)
            first = prepare(folder, selection)
            self.assertEqual(first["state"], "prepared")
            self.assertEqual(first, prepare(folder, selection))
            self.assertIn("Only their existing rights", first["packet"])
            self.assertIn("This preview has not been sent", first["packet"])
            self.assertNotIn("BILLING 888", first["packet"])
            with closing(sqlite3.connect(Path(folder) / STORE)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
                self.assertNotIn("BILLING 888", "\n".join(db.iterdump()))
                self.assertNotIn("existing paid editor adds", "\n".join(db.iterdump()))

    def test_conflict_does_not_overwrite_or_enqueue(self):
        with TemporaryDirectory() as folder:
            selection, body = self.seed(folder)
            with closing(DraftStore(Path(folder) / "drafts-v1.sqlite3")) as draft:
                draft.save(selection["product"], selection["draft"], selection["revision"],
                           {**body, "title": "Saved from another editor"})
            self.assertEqual(prepare(folder, selection), {"state":"conflict"})
            self.assertFalse((Path(folder) / STORE).exists())
            self.assertEqual(prepare(folder, {**selection, "launch":True}), {"state":"invalid"})

    def test_recover_once_without_changing_draft(self):
        with TemporaryDirectory() as folder:
            self.seed(folder)
            self.assertEqual(exercise(folder), {
                "state":"investigation_fixture","same_id":True,"local_receipt":True,
                "replay_refused":True,"unchanged":True,"scope":True})
