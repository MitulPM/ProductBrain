"""The fixed sealed CLI never creates or reads an ordinary workspace."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

_HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
_FLAGS = ("fixture_only","default_off","explicit_consent","agent_and_ui_once","repeat_excluded",
          "missing_partial_internal_excluded","diagnostics_separate","opt_out_stops","study_rows_purged",
          "product_bytes_preserved")


@unittest.skipUnless(sys.platform == "linux","The sealed replay packages for Linux.")
class CompletionCounterReplayTests(unittest.TestCase):
    def test_fixed_only_marker_and_disposable_cleanup(self):
        with TemporaryDirectory() as scratch:
            env = dict(os.environ,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_COMPLETION_COUNTER_FIXTURE",None)
            args = [sys.executable,str(_HANDSHAKE),"--completion-counter-fixture"]
            missing_marker = subprocess.run(args,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((missing_marker.returncode,missing_marker.stdout),(2,b""))
            env["PB_COMPLETION_COUNTER_FIXTURE"]="1"
            unwanted_argument = subprocess.run([*args,"--path=fixture.sqlite"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((unwanted_argument.returncode,unwanted_argument.stdout),(2,b""))
            accepted = subprocess.run(args,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(accepted.stdout),{"state":"completion_counter_replay",**dict.fromkeys(_FLAGS,True)})
            self.assertEqual(list(Path(scratch).iterdir()),[])


if __name__ == "__main__":
    unittest.main()
