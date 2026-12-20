import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engine.python.notion_references_replay import replay


class NotionReferencesReplay(unittest.TestCase):
    def test_fixed_summary_contains_no_fictional_passage_or_provider_metadata(self):
        result = replay()
        self.assertEqual(result.pop("state"), "notion_references_replay")
        self.assertEqual(len(result), 10)
        self.assertTrue(all(value is True for value in result.values()))

    @unittest.skipUnless(sys.platform == "linux", "Fixture engine mode is Linux-only")
    def test_fixed_guard_and_no_ordinary_workspace_data(self):
        command = [sys.executable,str(Path(__file__).resolve().parents[1]/"engine/python/handshake.py"),
                   "--notion-references-fixture"]
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            env = os.environ | {"HOME":path,"TMPDIR":path,"XDG_DATA_HOME":str(root/"data")}
            env.pop("PB_NOTION_REFERENCES_FIXTURE",None)
            denied = subprocess.run(command,cwd=path,env=env,capture_output=True,text=True,timeout=12)
            self.assertEqual((denied.returncode,denied.stdout),(2,""))
            allowed = subprocess.run(command,cwd=path,env=env | {"PB_NOTION_REFERENCES_FIXTURE":"1"},
                                     capture_output=True,text=True,timeout=12)
            self.assertEqual(allowed.returncode,0,allowed.stderr)
            self.assertEqual(json.loads(allowed.stdout),replay())
            self.assertEqual(list(root.iterdir()),[])
