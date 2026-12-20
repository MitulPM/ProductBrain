import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.claim_conflict_fixture import fixture


class ClaimConflictFixture(unittest.TestCase):
    def test_pair_snapshots_and_denial(self):
        result = fixture()
        scenarios = result["scenarios"]
        self.assertEqual(scenarios["denied"], {"state": "unavailable"})
        self.assertEqual({k: v["state"] for k, v in scenarios.items()}, {
            "opposite": "open_question", "disjoint": "different_context", "unknown": "unresolved",
            "same": "same_claim", "fallback": "unranked", "denied": "unavailable",
        })
        self.assertTrue(all(not x["policy_changed"] and x["ranking"] is None
                            for x in scenarios.values() if "policy_changed" in x))

    @unittest.skipUnless(sys.platform == "linux", "installed fixture is Linux-only")
    def test_guarded_fixture_process_has_no_writer(self):
        engine = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
        command = [sys.executable, "-B", str(engine), "--claim-conflict-fixture"]
        env = {k:v for k,v in os.environ.items() if k != "PB_CLAIM_CONFLICT_FIXTURE"}
        with TemporaryDirectory() as home:
            denied = subprocess.run(command, env=env, cwd=home, capture_output=True, timeout=4, check=False)
            self.assertEqual((denied.returncode, denied.stdout), (2, b""))
            opened = subprocess.run(command, env=env|{"PB_CLAIM_CONFLICT_FIXTURE":"1"}, cwd=home,
                                    capture_output=True, timeout=4, check=True)
            self.assertEqual(json.loads(opened.stdout),fixture())
            self.assertEqual(list(Path(home).iterdir()), [])
