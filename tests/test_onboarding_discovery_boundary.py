"""PRB-036 isolated discovery boundary, not an installed UX or provider test."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from engine.python.discovery_api import Discovery
from engine.python.draft_api import action


class OnboardingDiscoveryBoundary(unittest.TestCase):
    def test_reject_root_then_stage_single_note_without_changing_other_config(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source, other, workspace = (base / name for name in ("source", "other", "workspace"))
            for folder in (source, other, workspace):
                folder.mkdir()
            (source / "notes.md").write_text("# Real product notes", encoding="utf-8")
            (other / "fictional-example.md").write_text("# A fictional example", encoding="utf-8")
            initial = action(workspace, "read_draft", None)
            unrelated = workspace / "settings.json"
            unrelated.write_bytes(b'{"theme":"iris","provider":null}')
            existing = sorted(p.name for p in workspace.iterdir())

            discovery = Discovery(workspace)
            for denied in ("/", str(base / "not-present")):
                self.assertEqual(discovery("discover_preview", {"path": denied}), {"state": "unavailable"})
                self.assertEqual(sorted(p.name for p in workspace.iterdir()), existing)
            preview = discovery("discover_preview", {"path": str(source)})
            self.assertEqual([row["file"] for row in preview["files"]], ["notes.md"])
            self.assertFalse((workspace / "discovery-staging-v1.sqlite3").exists())
            stage = discovery("discover_step", {"selection": preview["selection"]})
            self.assertTrue(stage["done"])
            with closing(sqlite3.connect(workspace / "discovery-staging-v1.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT path FROM staged_source").fetchall(), [("notes.md",)])
            self.assertEqual(action(workspace, "read_draft", None), initial)
            self.assertEqual(unrelated.read_bytes(), b'{"theme":"iris","provider":null}')
