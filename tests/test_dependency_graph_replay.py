"""Qualification fixture is only synthetic, even when launched directly."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ENTRY = Path(__file__).resolve().parents[1] / "engine" / "python" / "handshake.py"


class DependencyGraphReplayTest(unittest.TestCase):
    def test_marker_only_cli_uses_no_durable_workspace_and_returns_fixed_exact_proof(self):
        with tempfile.TemporaryDirectory() as work:
            private = Path(work)
            env = {**os.environ, "HOME": str(private), "XDG_DATA_HOME": str(private)}
            env.pop("PB_DEPENDENCY_GRAPH_FIXTURE", None)
            command = [sys.executable, str(ENTRY), "--dependency-graph-fixture"]
            denied = subprocess.run(command, cwd=private, env=env, capture_output=True, check=False)
            self.assertEqual((denied.returncode, denied.stdout), (2, b""))
            result = subprocess.run(command, cwd=private, env={**env, "PB_DEPENDENCY_GRAPH_FIXTURE":"1"},
                                    capture_output=True, check=True)
            packet = json.loads(result.stdout)
            self.assertEqual(packet["state"], "dependency_graph_replay")
            self.assertTrue(all(packet["proof"].values()))
            self.assertEqual(set(packet["proof"]), {"path","cycle","bounded","staleRefused","directOnly","exactSources"})
            self.assertEqual([path["node"]["identity"] for path in packet["trace"]["paths"]], ["seat-rule","billing-rule"])
            self.assertEqual(len(packet["sources"]), 2)
            self.assertNotIn("foreign-impact", packet["sources"].values())
            self.assertEqual(list(private.iterdir()), [])
