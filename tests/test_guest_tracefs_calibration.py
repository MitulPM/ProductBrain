"""Source-only primitive tests; never invoke calibrate or touch tracefs."""
import importlib.util
from pathlib import Path
import unittest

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

    def test_no_global_writer_or_host_fallback(self):
        source = PATH.read_text()
        self.assertIn("guest_guard()\n    instance = ROOT /", source)
        self.assertIn('instance.rmdir()', source)
        self.assertNotIn('mount --', source)
        self.assertNotIn('trace_pipe', source)
        with self.assertRaises(M.Held):
            M.write(Path("/never-open"), "../tracing_on", "1")


if __name__ == "__main__":
    unittest.main()
