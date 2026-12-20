import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engine.python.github_evidence_replay import replay


class GitHubReplayTest(unittest.TestCase):
    def test_fixed_summary_records_no_fixture_contents(self):
        report = replay()
        self.assertEqual(report.pop("state"), "github_evidence_replay")
        self.assertEqual(len(report), 13)
        self.assertTrue(all(value is True for value in report.values()))

    @unittest.skipUnless(sys.platform == "linux", "The sealed replay command is Linux-only")
    def test_guard_required_and_no_usual_workspace_opened(self):
        entry = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
        command = [sys.executable,str(entry),"--github-evidence-fixture"]
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            environment = os.environ | {"HOME":path,"TMPDIR":path,"XDG_DATA_HOME":str(root/"data")}
            environment.pop("PB_GITHUB_EVIDENCE_FIXTURE",None)
            denied = subprocess.run(command,cwd=path,env=environment,capture_output=True,text=True,timeout=8)
            self.assertEqual((denied.returncode,denied.stdout),(2,""))
            allowed = subprocess.run(command,cwd=path,env=environment | {"PB_GITHUB_EVIDENCE_FIXTURE":"1"},
                                     capture_output=True,text=True,timeout=8)
            self.assertEqual(allowed.returncode,0,allowed.stderr)
            self.assertEqual(json.loads(allowed.stdout),replay())
            self.assertEqual(list(root.iterdir()),[])
