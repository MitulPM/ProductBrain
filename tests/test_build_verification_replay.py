"""The sealed CLI discloses only a fixed fictional qualification record."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

_HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
_FLAGS = ("fixture_only","build12_mismatch","build13_pass","older_receipt_preserved","crossed_build_denied",
          "inadmissible_proof_denied","self_verification_denied","correction_preview_only",
          "expired_and_replay_denied","single_completion_recovered")


@unittest.skipUnless(sys.platform == "linux","The sealed replay packages for Linux.")
class BuildVerificationReplayTests(unittest.TestCase):
    def test_rejects_missing_marker_or_extra_args_and_leaves_no_workspace(self):
        with TemporaryDirectory() as scratch:
            env = dict(os.environ,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_BUILD_VERIFICATION_FIXTURE",None)
            argv = [sys.executable,str(_HANDSHAKE),"--build-verification-fixture"]
            rejected = subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((rejected.returncode,rejected.stdout),(2,b""))
            env["PB_BUILD_VERIFICATION_FIXTURE"]="1"
            rejected = subprocess.run([*argv,"--input=fixture.sqlite"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((rejected.returncode,rejected.stdout),(2,b""))
            accepted = subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(accepted.stdout),{"state":"build_verification_replay",**dict.fromkeys(_FLAGS,True)})
            self.assertEqual(list(Path(scratch).iterdir()),[])


if __name__ == "__main__":
    unittest.main()
