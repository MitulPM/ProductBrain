"""Fixed offline CLI, not a live analytics adapter."""
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

_ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
_FLAGS = ("fixture_only","delta_exact","comparison_suppressed","threshold_question_once","two_episodes",
          "reasoning_linked","partial_reset_blocked","wrong_and_expired_denied","suspended_history_retained","no_policy_change")


@unittest.skipUnless(sys.platform == "linux","The sealed replay packages for Linux.")
class AggregateReplayTests(unittest.TestCase):
    def test_marker_only_and_exact_fixture_cleanup(self):
        with TemporaryDirectory() as scratch:
            env = dict(os.environ,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_AGGREGATE_RECONSIDERATION_FIXTURE",None)
            args = [sys.executable,str(_ENTRY),"--aggregate-reconsideration-fixture"]
            denied = subprocess.run(args,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((denied.returncode,denied.stdout),(2,b""))
            env["PB_AGGREGATE_RECONSIDERATION_FIXTURE"]="1"
            extra = subprocess.run([*args,"--provider=real"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((extra.returncode,extra.stdout),(2,b""))
            result = subprocess.run(args,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(result.stdout),{"state":"aggregate_reconsideration_replay",**dict.fromkeys(_FLAGS,True)})
            self.assertEqual(list(Path(scratch).iterdir()),[])


if __name__ == "__main__":
    unittest.main()
