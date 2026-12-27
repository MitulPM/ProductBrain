"""Source-only primitive tests; never invoke calibrate or touch tracefs."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / "scripts/b1_guest_suspend/tracefs_calibration.py"
SPEC = importlib.util.spec_from_file_location("guest_tracefs_calibration", PATH)
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class GuestTracefsCalibrationTests(unittest.TestCase):
    def test_tracefs_mount_exact(self):
        valid = "22 11 0:14 / /sys/kernel/tracing rw,relatime - tracefs tracefs rw"
        self.assertTrue(M.mount_identity(valid))
        self.assertFalse(M.mount_identity(valid.replace("tracefs", "tmpfs")))
        self.assertFalse(M.mount_identity(valid.replace(" / /sys", " /foreign /sys")))
        self.assertFalse(M.mount_identity(valid + "\n" + valid))
        self.assertFalse(M.mount_identity(""))

    def test_bounded_stock_ring_page_rounding(self):
        for size in (256, 259, 260):
            self.assertEqual(M.buffer_readback(256, str(size)+"\n"), size)
        for size in (1, 7, 16):
            self.assertEqual(M.buffer_readback(1, str(size)+"\n"), size)
        for requested, value in ((256,"255"),(256,"261"),(256,"0"),(256,"259 X"),
                                  (1,"0"),(1,"17"),(1,"256"),(4,"4"),(256,"PRIVATE")):
            with self.subTest(requested=requested,value=value), self.assertRaises(M.Held):
                M.buffer_readback(requested,value)

    def test_loss_requires_all_kernel_counters_and_monotonicity(self):
        zero = M.parse_stats("entries: 4\noverrun: 0\ncommit overrun: 0\ndropped events: 0")
        lost = M.parse_stats("entries: 8\noverrun: 7\ncommit overrun: 0\ndropped events: 0")
        self.assertEqual(M.delta({"cpu0":zero},{"cpu0":lost})["overrun"], 7)
        for raw in ("overrun: 1", "overrun: 0\ncommit overrun: 0\ndropped events: -1",
                    "overrun: 0\noverrun: 0\ncommit overrun: 0\ndropped events: 0"):
            with self.assertRaises(M.Held):
                M.parse_stats(raw)
        with self.assertRaises(M.Held):
            M.delta({"cpu0":lost},{"cpu0":zero})
        with self.assertRaises(M.Held):
            M.delta({"cpu0":zero},{"cpu1":zero})

    def test_exact_named_event_and_formatted_syscall(self):
        prefix = "           python3-172   [001] ....  123.456789: "
        result = M.event_counts("# tracer: nop\n" + "\n".join(prefix + e for e in (
            "sys_openat(dfd: ffffff9c, filename: 1, flags: 0, mode: 0)",
            "sys_openat -> 0x3", "sys_enter_read: fd=3", "sys_exit_read: ret=0",
            "sched_process_fork: comm=python3 pid=172 child_comm=python3 child_pid=173",
            "sched_process_exit: comm=python3 pid=172 prio=120")), 172)
        for event in ("sys_enter_openat","sys_exit_openat","sys_enter_read",
                      "sys_exit_read","sched_process_fork","sched_process_exit"):
            self.assertEqual(result[event], 1)
        for row in (prefix.replace("-172", "-173") + "sys_enter_read: fd=3",
                    prefix + "another_event: metadata", prefix + "sys_unknown(1)",
                    "CPU:1 [LOST 100 EVENTS]"):
            with self.assertRaises(M.Held):
                M.event_counts(row, 172)

    def test_held_projection_stage_is_fixed_and_redacted(self):
        for stage in M.STAGES:
            with self.subTest(stage=stage), patch.object(M, "calibrate", side_effect=M.Held("PRIVATE", stage)):
                self.assertEqual(M.report(), {"state":"held","stage":stage,
                    "fd_object_causality_qualified":False,"stock_broker_causality_qualified":False})
        with patch.object(M, "calibrate", side_effect=M.Held("PRIVATE","PRIVATE")):
            self.assertEqual(M.report()["stage"], "unknown")
        with patch.object(M, "calibrate", side_effect=OSError("PRIVATE")):
            self.assertEqual(M.report()["stage"], "unknown")

    def test_stage_scope_preserves_specific_inner_failure_and_redacts_external_error(self):
        for error in (M.Held("PRIVATE"), OSError("PRIVATE"), ValueError("PRIVATE")):
            with self.assertRaises(M.Held) as failure:
                with M.at("positive_gate"):
                    with M.at("positive_rows"):
                        raise error
            self.assertEqual(failure.exception.stage, "positive_rows")

    def test_no_global_writer_or_host_fallback(self):
        source = PATH.read_text()
        self.assertIn('guest_guard()\n    with at("instance_create"):\n        instance = ROOT /', source)
        self.assertIn('instance.rmdir()', source)
        self.assertNotIn('mount --', source)
        self.assertNotIn('trace_pipe', source)
        with self.assertRaises(M.Held):
            M.write(Path("/never-open"), "../tracing_on", "1")


if __name__ == "__main__":
    unittest.main()
