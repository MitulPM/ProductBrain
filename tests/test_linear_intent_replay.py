"""Sealed Linear replay accepts only its guarded flag and emits no provider metadata."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
FLAGS = ("fixture_only", "exact_original", "edited_attribution", "selected_backlink",
         "closed_not_deployment", "unauthorized_selection", "inert_prose", "unbound_fallback")


@unittest.skipUnless(sys.platform == "linux", "The sealed replay packages for Linux.")
class LinearReplay(unittest.TestCase):
    def test_fixed_protocol_no_workspaces_or_prose_leaked(self):
        with TemporaryDirectory() as scratch:
            env = dict(os.environ,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_LINEAR_INTENT_FIXTURE",None)
            command = [sys.executable,str(HANDSHAKE),"--linear-intent-fixture"]
            missing = subprocess.run(command,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((missing.returncode,missing.stdout),(2,b""))
            env["PB_LINEAR_INTENT_FIXTURE"] = "1"
            extra = subprocess.run([*command,"--issue=untrusted"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((extra.returncode,extra.stdout),(2,b""))
            result = subprocess.run(command,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(result.stdout),{"state":"linear_intent_replay",**dict.fromkeys(FLAGS,True)})
            self.assertEqual(result.stderr,b"")
            self.assertEqual(list(Path(scratch).iterdir()),[])
