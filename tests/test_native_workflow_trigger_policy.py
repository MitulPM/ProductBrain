"""Structural native workflow policy checks; not a substitute for hosted proof."""
from pathlib import Path
import re
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/".github/workflows/desktop-linux.yml"
NATIVE_PATHS="desktop/**, engine/**, scripts/package_linux_engine.py, scripts/rehearse_linux_install.py, scripts/smoke_linux_*.py, scripts/verify_desktop_linux.sh, tests/test_approval_owner_ipc.py, tests/test_observed_guest_billing.py, tests/disposable_pilot_adapter.py, tests/disposable_pilot/**, .github/workflows/desktop-linux.yml"


class NativeWorkflowTriggerPolicy(TestCase):
    def test_only_named_integration_release_pushes_and_all_tags(self):
        text=FILE.read_text()
        push=re.search(r"(?ms)^  push:\n(.*?)^  pull_request:",text)
        self.assertIsNotNone(push)
        self.assertEqual(push.group(1).splitlines(),[
            "    branches: [main, develop, 'release/**']",
            "    tags: ['**']",
            "    paths: ["+NATIVE_PATHS+"]",
        ])

    def test_pull_request_has_all_existing_paths_no_base_filter(self):
        text=FILE.read_text()
        pull=re.search(r"(?ms)^  pull_request:\n(.*?)^concurrency:",text)
        self.assertIsNotNone(pull)
        self.assertEqual(pull.group(1).splitlines(),["    paths: ["+NATIVE_PATHS+"]"])
        # No job-level skip pretending to be a qualified check.
        job=re.search(r"(?ms)^  linux-desktop:\n(.*?)^    steps:",text)
        self.assertIsNotNone(job)
        self.assertNotIn("if:",job.group(1))

    def test_integrated_develop_and_registered_pr_native_guards_remain(self):
        text=FILE.read_text()
        full_push="github.event_name == 'push' && github.ref == 'refs/heads/develop'"
        # Exact current combined PR branch is already among all full guards.
        branch="github.head_ref == 'feat/ordinary-full-page-reader'"
        blocks=dict(re.findall(r"(?m)^          (PB_[A-Z0-9_]+): >-\n((?:            [^\n]+\n)+)",text))
        prepare=re.search(r"(?ms)^      - name: Prepare pinned Codex for the synthetic host qualification\n        if: >-\n(.*?)^        shell:",text)
        self.assertIsNotNone(prepare)
        blocks["PINNED_CODEX_SETUP"]=prepare.group(1)
        for name in ("PINNED_CODEX_SETUP","PB_ORDINARY_BUILD_CHAIN_SMOKE","PB_ORDINARY_CODEX_CHAIN_SMOKE",
                     "PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE","PB_ORDINARY_NATIVE_FIRST_ATTACHMENT_SMOKE",
                     "PB_ORDINARY_LEGACY_ARCHIVE_PICKER_SMOKE","PB_ORDINARY_DISCOVERY_PICKER_SMOKE",
                     "PB_PARALLEL_GUI_REQUESTED"):
            with self.subTest(name=name):
                expr=blocks[name]
                self.assertIn(full_push,expr)
                self.assertIn(branch,expr)
                self.assertIn("github.base_ref == 'develop'",expr)
                self.assertIn("github.event.pull_request.head.repo.full_name == github.repository",expr)
        for name in ("PB_ORDINARY_GUI_SMOKE","PB_ORDINARY_BASELINE_GUI_SMOKE"):
            self.assertIn(full_push,blocks[name])
            self.assertIn("github.event_name == 'pull_request' && github.base_ref == 'develop'",blocks[name])
