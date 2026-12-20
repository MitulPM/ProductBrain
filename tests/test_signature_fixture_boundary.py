"""Guard the packaged protocol's no-workspace fixture and exact references."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.product_diff_fixture import exact_evidence, signature_fixture


class SignatureFixtureBoundary(unittest.TestCase):
    def test_canonical_and_fixed_views_keep_ids_and_exact_source_locators(self):
        payload = signature_fixture()
        states = payload["comparison"], payload["refreshed"]
        self.assertNotEqual(states[0]["proposal_revision"], states[1]["proposal_revision"])
        self.assertEqual([row["id"] for row in states[0]["rows"]],
                         [row["id"] for row in payload["fixed_rows"]])
        for state in states:
            self.assertEqual(state["authority"], "comparison_only")
            self.assertFalse("receipt" in state or "approved" in state)
            self.assertEqual(len(state["rows"]), 4)
            self.assertEqual(len(state["controls"]), 2)
        for source in payload["originals"]:
            self.assertEqual(exact_evidence(source["reference"], source["start_line"], source["end_line"])["text"],
                             source["text"])
        self.assertEqual(exact_evidence("fixture-billing-control#text", 2, 3), {"state": "unavailable"})

    @unittest.skipUnless(sys.platform == "linux", "packaged fixture is Linux-only")
    def test_engine_process_has_no_workspace_side_effect(self):
        engine = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
        with TemporaryDirectory() as work:
            command = [sys.executable, "-B", engine, "--signature-review-fixture"]
            env = {key: value for key, value in os.environ.items() if key != "PB_SIGNATURE_FIXTURE"}
            denied = subprocess.run(command, env=env, cwd=work, capture_output=True, timeout=4, check=False)
            self.assertEqual((denied.returncode, denied.stdout), (2, b""))
            allowed = subprocess.run(command, env=env | {"PB_SIGNATURE_FIXTURE": "1"}, cwd=work,
                                     capture_output=True, timeout=4, check=True)
            self.assertEqual(json.loads(allowed.stdout), signature_fixture())
            self.assertEqual(list(Path(work).iterdir()), [])
