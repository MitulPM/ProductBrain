"""Structural native workflow policy checks; not a substitute for hosted proof."""
from pathlib import Path
import re
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/".github/workflows/desktop-linux.yml"
NATIVE_PATHS="desktop/**, engine/**, scripts/package_linux_engine.py, scripts/rehearse_linux_install.py, scripts/smoke_linux_*.py, scripts/smoke_linux_marker_registry.json, scripts/verify_desktop_linux.sh, tests/test_approval_owner_ipc.py, tests/test_workspace_recovery.py, tests/test_observed_guest_billing.py, tests/disposable_pilot_adapter.py, tests/disposable_pilot/**, tests/data/rule-billing-relationships.json, .github/workflows/desktop-linux.yml"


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
                self.assertIn("github.head_ref == 'feat/ordinary-retained-pagination'",expr)
                self.assertIn("github.head_ref == 'feat/ordinary-product-understanding'",expr)
                self.assertIn("github.head_ref == 'feat/ordinary-linked-local-watch'",expr)
                self.assertIn("github.head_ref == 'feat/ordinary-measurement-watch'",expr)
                self.assertIn("github.head_ref == 'test/correction-routing-full72'",expr)
                self.assertIn("github.head_ref == 'test/product-impact-full75'",expr)
                self.assertIn("github.base_ref == 'develop'",expr)
                self.assertIn("github.event.pull_request.head.repo.full_name == github.repository",expr)
        for name in ("PB_ORDINARY_GUI_SMOKE","PB_ORDINARY_BASELINE_GUI_SMOKE"):
            self.assertIn(full_push,blocks[name])
            self.assertIn("github.event_name == 'pull_request' && github.base_ref == 'develop'",blocks[name])

        shell=(ROOT/"scripts/verify_desktop_linux.sh").read_text()
        start=shell.index('if [[ "${PB_PARALLEL_GUI_REQUESTED:-0}" != 1 ]]; then')
        end=shell.index('\n\n# Start the pinned rollback package',start)
        self.assertTrue(shell[start:end].rstrip().endswith('fi'))
        gate=shell[start:end]
        workflow_branches=set(re.findall(r"github.head_ref == '([^']+)'",blocks["PB_PARALLEL_GUI_REQUESTED"]))
        shell_branches=set(re.findall(r'"\$\{GITHUB_HEAD_REF:-\}" == ([^ )]+)',gate))
        self.assertEqual(workflow_branches,shell_branches)
        self.assertEqual(workflow_branches,{"chore/qualify-parallel-native","feat/pcr001-rename-audience",
                                           "feat/ordinary-full-page-reader","feat/ordinary-retained-pagination",
                                           "feat/ordinary-product-understanding","test/relationship-on-actual87","test/purpose-goal-history-after69","test/product-diff-repaired63","feat/ordinary-linked-local-watch","feat/ordinary-measurement-watch","test/correction-routing-full72","test/product-impact-full75"})
        self.assertIn('"${GITHUB_BASE_REF:-}" == develop',gate)
        self.assertIn('"$(nproc)" -lt 4',gate)
        required=("PB_ORDINARY_GUI_SMOKE","PB_ORDINARY_BASELINE_GUI_SMOKE","PB_ORDINARY_LEGACY_ARCHIVE_PICKER_SMOKE",
                  "PB_ORDINARY_DISCOVERY_PICKER_SMOKE","PB_ORDINARY_CODEX_CHAIN_SMOKE","PB_ORDINARY_BUILD_CHAIN_SMOKE",
                  "PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE","PB_ORDINARY_NATIVE_FIRST_ATTACHMENT_SMOKE")
        for name in required:self.assertIn('"${'+name+':-0}" != 1',gate)
        # Evaluate the exact shell predicate, not a reimplemented condition.
        # Workflow same-repo check above forbids requesting the rollout from a fork.
        import os,shutil,subprocess
        if shutil.which("bash"):
            base={**os.environ,**{name:"1" for name in required},"PB_PARALLEL_GUI_REQUESTED":"1",
                  "GITHUB_EVENT_NAME":"pull_request","GITHUB_BASE_REF":"develop","GITHUB_REF":"refs/pull/79/merge",
                  "GITHUB_HEAD_REF":"feat/ordinary-retained-pagination","MOCK_CPU":"4"}
            script='approval_status=0; parallel_gui=0; early_shard=0; nproc(){ printf "%s\\n" "$MOCK_CPU"; };\n'+gate+'\nprintf "RESULT:%s:%s\\n" "$parallel_gui" "$approval_status"'
            for edits,expected in (({},"1:0"),({"GITHUB_HEAD_REF":"feat/ordinary-product-understanding"},"1:0"),
                 ({"GITHUB_HEAD_REF":"test/relationship-on-actual87"},"1:0"),({"GITHUB_HEAD_REF":"test/purpose-goal-history-after69"},"1:0"),({"GITHUB_HEAD_REF":"test/product-diff-repaired63"},"1:0"),({"GITHUB_HEAD_REF":"feat/ordinary-linked-local-watch"},"1:0"),({"GITHUB_HEAD_REF":"feat/ordinary-measurement-watch"},"1:0"),({"GITHUB_HEAD_REF":"test/correction-routing-full72"},"1:0"),({"GITHUB_HEAD_REF":"test/product-impact-full75"},"1:0"),({"GITHUB_HEAD_REF":"feat/unregistered"},"0:0"),
                 ({"GITHUB_BASE_REF":"main"},"0:0"),({"PB_PARALLEL_GUI_REQUESTED":"0"},"0:0"),
                 ({"PB_ORDINARY_DISCOVERY_PICKER_SMOKE":"0"},"0:1"),({"MOCK_CPU":"3"},"0:0"),
                 ({"GITHUB_EVENT_NAME":"push","GITHUB_REF":"refs/heads/develop"},"1:0"),
                 ({"GITHUB_EVENT_NAME":"push","GITHUB_REF":"refs/heads/release/candidate"},"0:0")):
                with self.subTest(edits=edits):
                    result=subprocess.run(["bash","-c",script],env={**base,**edits},capture_output=True,text=True,check=True,timeout=5)
                    self.assertEqual(result.stdout.splitlines()[-1],"RESULT:"+expected)


    def test_parallel_ordinary_starts_after_install_before_independent_fixtures(self):
        import subprocess
        shell=(ROOT/"scripts/verify_desktop_linux.sh").read_text()
        start=shell.index("time smoke_first_launch\n")
        end=shell.index('if [[ ( "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}"',start)
        phase=shell[start:end]
        mock="""
        smoke_first_launch(){ echo TRACE:installed; return "${INSTALL_EXIT:-0}"; }
        smoke_workspace(){ echo TRACE:workspace; }
        smoke_draft(){ echo "TRACE:$1"; }
        smoke_qualification(){ echo TRACE:qualification; }
        start_gui_lane(){ echo "TRACE:lane:$1:$2"; }
        """
        for enabled,expected in (("1",["installed","lane:ordinary:99","workspace","denials-only","readonly-cases-only","draft-only","qualification"]),
                                 ("0",["installed","workspace","denials-only","readonly-cases-only","draft-only","qualification"])):
            result=subprocess.run(["bash","-c","set -e; parallel_gui="+enabled+"; "+mock+phase],text=True,capture_output=True,check=True)
            self.assertEqual([line[6:] for line in result.stdout.splitlines() if line.startswith("TRACE:")],expected)
        result=subprocess.run(["bash","-c","set -e; parallel_gui=1; INSTALL_EXIT=3; "+mock+phase],text=True,capture_output=True)
        self.assertEqual(result.returncode,3)
        self.assertNotIn("TRACE:lane:",result.stdout)
        self.assertEqual(shell.count("start_gui_lane ordinary 99"),1)
        self.assertIn("xvfb-run -a -n 399 -e /dev/stderr",shell)
        self.assertIn("start_gui_lane legacy 199",shell)
        self.assertIn("start_gui_lane discovery 299",shell)
        joined=shell[shell.index('join_gui_lanes\n',shell.index('legacy_status=0')):shell.index('Timing: parallel native GUI lanes joined',shell.index('legacy_status=0'))]
        self.assertIn('cat "$root/gui-early.log" >> "$root/gui-ordinary.log"',joined)
        self.assertIn('gui_results[ordinary]=1',joined)
        self.assertLess(shell.index('join_gui_lanes\n',shell.index('legacy_status=0')),shell.index("time rehearse",shell.index('legacy_status=0')))

    def test_early_ordinary_receives_exact_installed_engine_before_start(self):
        import subprocess
        from tempfile import TemporaryDirectory
        shell=(ROOT/"scripts/verify_desktop_linux.sh").read_text()
        start=shell.index("time smoke_first_launch\n")
        end=shell.index('if [[ ( "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}"',start)
        phase=shell[start:end]
        # Execute the actual prerequisite checks from the ordinary GUI
        # lane, not a mock that blindly records invocation success.
        guard=shell[shell.index("smoke_ordinary_gui() {"):shell.index('mkdir -p "$work"/{home,cache,data,config,run,tmp}',shell.index("smoke_ordinary_gui() {"))]
        mock="""
        smoke_first_launch(){ echo TRACE:installed; }
        smoke_workspace(){ :; }
        smoke_draft(){ :; }
        smoke_qualification(){ :; }
        productbrain(){ :; }
        dpkg(){
          [[ "$*" == '-L product-brain' ]] || return 9
          case "${ENGINE_CASE:-single}" in
            single) printf '%s\n' "$ENGINE";;
            missing) :;;
            duplicate) printf '%s\n' "$ENGINE" "$ENGINE";;
          esac
        }
        start_gui_lane(){ smoke_ordinary_gui "$@"; }
        """
        with TemporaryDirectory() as root:
            engine=Path(root)/"productbrain-engine"
            engine.write_text("#!/bin/sh\nexit 0\n");engine.chmod(0o700)
            env=("set -euo pipefail; parallel_gui=1; RUNNER_TEMP=$1; ENGINE=$2; "+
                 "PB_ORDINARY_GUI_SMOKE=1; PB_ORDINARY_BASELINE_GUI_SMOKE=1; "+
                 "PB_ORDINARY_CODEX_CHAIN_SMOKE=1; PB_ORDINARY_BUILD_CHAIN_SMOKE=1; "+
                 "PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE=1; PB_ORDINARY_NATIVE_FIRST_ATTACHMENT_SMOKE=1; "+
                 "PB_CODEX_FIXTURE_EXE=$ENGINE; GITHUB_ACTIONS=true; ")
            result=subprocess.run(["bash","-c",env+mock+guard+'echo TRACE:guard-passed; }\n'+phase,
                                   "fixture",root,str(engine)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertIn("TRACE:guard-passed",result.stdout)
            for case in ("missing","duplicate"):
                with self.subTest(case=case):
                    refused=subprocess.run(["bash","-c",env+"ENGINE_CASE="+case+"; "+mock+guard+'echo TRACE:guard-passed; }\n'+phase,
                                           "fixture",root,str(engine)],capture_output=True,text=True)
                    self.assertNotEqual(refused.returncode,0)
                    self.assertNotIn("TRACE:guard-passed",refused.stdout)
