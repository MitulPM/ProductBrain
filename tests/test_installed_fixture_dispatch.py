"""Each bundled fixture flag must retain its own isolated entry branch."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class InstalledFixtureDispatch(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux-only fixture CLI")
    def test_entry_modes_remain_independently_guarded(self):
        handshake = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
        modes = [
            ("--signature-review-fixture", "PB_SIGNATURE_FIXTURE", "signature_fixture"),
            ("--dependency-graph-fixture", "PB_DEPENDENCY_GRAPH_FIXTURE", "dependency_graph_replay"),
            ("--claim-conflict-fixture", "PB_CLAIM_CONFLICT_FIXTURE", "claim_conflict_fixture"),
            ("--stakeholder-document-fixture", "PB_STAKEHOLDER_DOCUMENT_FIXTURE", "stakeholder_document_replay"),
            ("--build-verification-fixture", "PB_BUILD_VERIFICATION_FIXTURE", "build_verification_replay"),
            ("--grouped-approval-fixture", "PB_GROUPED_APPROVAL_FIXTURE", "grouped_approval_replay"),
            ("--portable-contract-fixture", "PB_PORTABLE_CONTRACT_FIXTURE", "portable_contract_replay"),
            ("--completion-counter-fixture", "PB_COMPLETION_COUNTER_FIXTURE", "completion_counter_replay"),
            ("--github-evidence-fixture", "PB_GITHUB_EVIDENCE_FIXTURE", "github_evidence_replay"),
            ("--selected-file-watch-fixture", "PB_SELECTED_FILE_WATCH_FIXTURE", "selected_file_watch_replay"),
            ("--connector-contract-fixture", "PB_CONNECTOR_CONTRACT_FIXTURE", "connector_contract_replay"),
            ("--durable-connector-sync-fixture", "PB_DURABLE_CONNECTOR_SYNC_FIXTURE", "durable_connector_sync_replay"),
            ("--notion-references-fixture", "PB_NOTION_REFERENCES_FIXTURE", "notion_references_replay"),
            ("--aggregate-reconsideration-fixture", "PB_AGGREGATE_RECONSIDERATION_FIXTURE", "aggregate_reconsideration_replay"),
            ("--linear-intent-fixture", "PB_LINEAR_INTENT_FIXTURE", "linear_intent_replay"),
            ("--changed-evidence-fixture", "PB_CHANGED_EVIDENCE_FIXTURE", "changed_evidence_replay"),
            ("--portable-host-fixture", "PB_PORTABLE_HOST_FIXTURE", "portable_host_replay"),
            ("--connector-containment-fixture", "PB_CONNECTOR_CONTAINMENT_FIXTURE", "connector_containment_replay"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for mode, key, expected in modes:
                with self.subTest(mode=mode):
                    command = [sys.executable, "-B", str(handshake), mode]
                    bad = subprocess.run(command, cwd=directory, env={}, capture_output=True, timeout=15)
                    self.assertEqual((bad.returncode, bad.stdout), (2, b""), bad.stderr)
                    good = subprocess.run(command, cwd=directory, env={key:"1"}, capture_output=True, timeout=15)
                    self.assertEqual(good.returncode, 0, good.stderr)
                    self.assertEqual(json.loads(good.stdout)["state"], expected)
            self.assertEqual(list(Path(directory).iterdir()), [])
