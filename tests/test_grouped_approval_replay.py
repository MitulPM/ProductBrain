"""Exercise the same fixed entry point used by the packaged desktop fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"


@unittest.skipUnless(sys.platform == "linux", "Installed fixture is Linux-only.")
class GroupedReplayTest(unittest.TestCase):
    def test_fixed_command_with_and_without_marker_and_no_workspace(self):
        expected = {
            "state":"grouped_approval_replay", "fixture_only":True,
            "stale_bytes":True, "stale_generation":True, "crossed_scope":True,
            "extra_or_missing_case":True, "denied_no_effect":True,
            "single_winner":True, "rollback":True, "exact_read_only_lookup":True, "original_unchanged":True,
        }
        with TemporaryDirectory() as stage:
            env = dict(os.environ, TMPDIR=stage, XDG_DATA_HOME=stage, PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_GROUPED_APPROVAL_FIXTURE", None)
            argv = [sys.executable, str(HANDSHAKE), "--grouped-approval-fixture"]
            for marker in (None, "wrong"):
                if marker is not None:
                    env["PB_GROUPED_APPROVAL_FIXTURE"] = marker
                denied = subprocess.run(argv, cwd=stage, env=env, timeout=8, capture_output=True)
                self.assertEqual((denied.returncode, denied.stdout), (2,b""))
                self.assertEqual(list(Path(stage).iterdir()), [])
            env["PB_GROUPED_APPROVAL_FIXTURE"] = "1"
            denied = subprocess.run([*argv,"--input=untrusted.sqlite"], cwd=stage, env=env, timeout=8, capture_output=True)
            self.assertEqual((denied.returncode, denied.stdout), (2,b""))
            allowed = subprocess.run(argv, cwd=stage, env=env, timeout=8, capture_output=True, check=True)
            self.assertEqual(json.loads(allowed.stdout), expected)
            self.assertEqual(list(Path(stage).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
