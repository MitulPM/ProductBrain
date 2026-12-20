from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from engine.python.discovery_api import Discovery
from engine.python.draft_api import action


class DiscoveryApiTest(unittest.TestCase):
    def test_preview_never_persists_bytes_and_step_requires_bound_selection(self):
        with tempfile.TemporaryDirectory() as t:
            root, workspace = Path(t)/"notes", Path(t)/"workspace"
            root.mkdir(); workspace.mkdir()
            action(workspace, "read_draft", None)
            for i in range(5):
                (root/f"{i}.md").write_text(f"# Heading {i}")
            api = Discovery(workspace)
            path = {"path":str(root)}
            self.assertEqual(api("discover_step", path), {"state":"unavailable"})
            preview = api("discover_preview", path)
            self.assertEqual(preview["folder"], "notes")
            self.assertNotIn(str(root), repr(preview))
            db = workspace/"discovery-staging-v1.sqlite3"
            self.assertFalse(db.exists())
            valid = {"selection":preview["selection"]}
            self.assertEqual(api("discover_step", {"selection":"unauthorized"}), {"state":"unavailable"})
            first = api("discover_step", valid)
            self.assertFalse(first["done"])
            self.assertEqual(len(first["files"]), 3)
            reopened = Discovery(workspace)
            reapproved = reopened("discover_preview", path)
            next_result = reopened("discover_step", {"selection":reapproved["selection"]})
            self.assertTrue(next_result["done"])
            self.assertEqual([row["file"] for row in next_result["files"]], ["3.md", "4.md"])
            with closing(sqlite3.connect(db)) as check:
                self.assertEqual(check.execute("SELECT count(*) FROM staged_source").fetchone(), (5,))
            self.assertEqual(reopened("discover_discard", {"selection":reapproved["selection"]}), {"state":"discarded"})
