"""Diagnostics and cleanup only; not installed product proof."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scripts import smoke_linux_progress as progress
from scripts import smoke_linux_ordinary_gui as ordinary

ROOT = Path(__file__).resolve().parents[1]


class NativeCIProgressTests(TestCase):
    def test_workflow_profiles_only_the_same_repo_integration_preview(self):
        workflow=(ROOT / ".github" / "workflows" / "desktop-linux.yml").read_text()
        expected=("          PB_NATIVE_PROFILE: >-\n"
                  "            ${{ (github.event_name == 'pull_request' && github.base_ref == 'develop'\n"
                  "            && github.head_ref == 'feat/ordinary-product-understanding'\n"
                  "            && github.event.pull_request.head.repo.full_name == github.repository) && '1' || '0' }}")
        self.assertEqual(workflow.count("PB_NATIVE_PROFILE:"),1)
        self.assertIn(expected,workflow)
        shell=(ROOT / "scripts" / "verify_desktop_linux.sh").read_text()
        self.assertIn('[[ "${PB_NATIVE_PROFILE:-0}" != 1 ]] || native_profile=1',shell)
        self.assertIn('PB_NATIVE_PROFILE="$native_profile"',shell)

    def test_only_complete_unique_terminal_counts_expose_no_content(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            ordinary_log = root / "gui-ordinary.log"
            ordinary_log.write_bytes(b"secret-owner@example.invalid\n"
                                     b"PRODUCTBRAIN_ORDINARY_X_PASS\n"
                                     b"PRODUCTBRAIN_ORDINARY_X_PASS\n"
                                     b"prefix PRODUCTBRAIN_ORDINARY_Y_PASS\n"
                                     b"PRODUCTBRAIN_ORDINARY_Z_PASS")
            (root / "gui-legacy.log").symlink_to(ordinary_log)
            value = progress.progress_line(root, 1200, (100, 20), ((200, 80), 512))
            self.assertEqual(json.loads(value.removeprefix("Native CI progress: ")), {
                "elapsed_ms": 1200,
                "terminal_counts": {"ordinary": 1, "legacy": None, "discovery": 0},
                "runner_cpu_busy_pct": 60.0,
                "runner_mem_available_mib": 512,
            })
            self.assertNotIn("secret", value)
            self.assertNotIn("PRODUCTBRAIN_", value)
            self.assertNotIn(str(root), value)
            with ordinary_log.open("ab") as stream:
                stream.truncate(progress.MAX_LOG_BYTES + 1)
            self.assertIsNone(progress.terminal_count(ordinary_log))

    def test_bounded_aggregate_resources_and_counter_reset(self):
        with TemporaryDirectory() as temp:
            proc = Path(temp)
            (proc / "stat").write_text("cpu 10 20 30 40 50 60 70 80 999 999\n")
            (proc / "meminfo").write_text("MemAvailable:  1048576 kB\nPrivateLabel: 12 kB\n")
            self.assertEqual(progress.runner_sample(proc), ((360, 270), 1024))
            self.assertEqual(progress.busy_percent((360, 270), (400, 290)), 50.0)
            self.assertIsNone(progress.busy_percent((400, 290), (360, 270)))
            self.assertIsNone(progress.busy_percent((1, 0), (2, 3)))
            (proc / "stat").write_text("wrong\n")
            (proc / "meminfo").write_text("MemAvailable: nope kB\n")
            self.assertEqual(progress.runner_sample(proc), (None, None))

    def test_baseline_timing_emits_only_measurement(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"PB_NATIVE_PROFILE": "0"}):
            ordinary.native_baseline_timing_record("historical-decisions-and-memo", 1.25)
        self.assertEqual(out.getvalue(), "")
        with redirect_stdout(out), mock.patch.dict(os.environ, {"PB_NATIVE_PROFILE": "1"}):
            ordinary.native_baseline_timing_record("historical-decisions-and-memo", 1.25)
        self.assertEqual(json.loads(out.getvalue().removeprefix("Native CI timing: ")), {
            "kind": "baseline-subphase", "phase": "historical-decisions-and-memo", "elapsed_ms": 1250,
        })
        self.assertNotIn("PASS", out.getvalue())

    def test_parent_death_guard_rejects_changed_parent(self):
        with mock.patch.object(progress.os, "getppid", return_value=9):
            self.assertFalse(progress.arm_parent_death(8))
        with mock.patch.object(progress.os, "getppid", side_effect=(9, 10)):
            with mock.patch.object(progress.ctypes, "CDLL") as library:
                library.return_value.prctl.return_value = 0
                self.assertFalse(progress.arm_parent_death(9))

    def test_join_reaps_monitor_and_preserves_real_lane_status(self):
        shell = (ROOT / "scripts" / "verify_desktop_linux.sh").read_text()
        join = shell[shell.index("join_gui_lanes() {"):shell.index("\napproval_status=0")]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            # Run the exact shell join function with harmless synthetic jobs,
            # one deliberately non-zero. No privileged/native application run.
            script = r'''
set -euo pipefail
declare -A gui_pids=() gui_results=()
gui_progress_pid=""
root="$1"
''' + join + r'''
(sleep .5; echo PRODUCTBRAIN_ORDINARY_FAKE_PASS; exit 7) >"$root/gui-ordinary.log" &
gui_pids[ordinary]=$!
(sleep .25; exit 0) >"$root/gui-legacy.log" &
gui_pids[legacy]=$!
join_gui_lanes
[[ "${gui_results[ordinary]}" == 7 && "${gui_results[legacy]}" == 0 ]]
[[ ! -v 'gui_pids[ordinary]' && ! -v 'gui_pids[legacy]' && -z "$gui_progress_pid" ]]
[[ -z "$(jobs -pr)" ]]
echo "synthetic joins checked"
'''
            for enabled in ("0", "1", "not-boolean"):
                with self.subTest(enabled=enabled):
                    result = subprocess.run(["bash", "-c", script, "--", str(root)], cwd=ROOT,
                                            env={**os.environ, "GITHUB_ACTIONS": "true", "PB_NATIVE_PROFILE": enabled},
                                            text=True, capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual("Native CI progress: " in result.stdout, enabled == "1")
                    self.assertIn("synthetic joins checked", result.stdout)
                    self.assertNotIn("PRODUCTBRAIN_", result.stdout)



    def test_fixed_active_phase_and_early_lane_only(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"gui-ordinary.log").write_bytes(b"Native phase start: baseline-and-build\nsecret path never output\n")
            (root/"gui-early.log").write_bytes(b"Native phase start: stable-case-edit\nPRODUCTBRAIN_ORDINARY_STABLE_CASE_EDIT_PASS\n")
            row=json.loads(progress.progress_line(root,1200,None,(None,None)).split(": ",1)[1])
            self.assertEqual(row["active_phases"],{"ordinary":"baseline-and-build","early":"stable-case-edit"})
            self.assertEqual(row["terminal_counts"]["early"],1)
            self.assertNotIn("secret",str(row))

if __name__ == "__main__":
    import unittest
    unittest.main()
