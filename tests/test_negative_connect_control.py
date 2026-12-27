import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import negative_connect_control as control

class NegativeConnectControl(unittest.TestCase):
    rows=["sys_socket(family: 2, type: 80001, protocol: 0)",
          "sys_socket -> 0x3","sys_bind(fd: 3, umyaddr: 1234, addrlen: 10)","sys_bind -> 0x0",
          "sys_socket(family: 2, type: 80001, protocol: 0)","sys_socket -> 0x4",
          "sys_connect(fd: 4, uservaddr: 5678, addrlen: 10)","sys_connect -> 0xffffffffffffff91",
          "sys_close(fd: 4)","sys_close -> 0x0","sys_close(fd: 3)","sys_close -> 0x0",
          "sched_process_exit: comm=python3 pid=123 prio=120"]
    def raw(self,rows,entries=None,written=None):
        n=len(rows)
        return f"# entries-in-buffer/entries-written: {n if entries is None else entries}/{n if written is None else written}   #P:2\n"+"".join(f"test-123 [001] .... 1.{i:06}: {row}\n" for i,row in enumerate(rows))
    def test_exact_refusal_is_not_provider_absence(self):
        result=control.parse(self.raw(self.rows),123)
        self.assertTrue(result["connect_denied"])
        self.assertTrue(result["socket_returns_bound"])
        self.assertFalse(result["provider_trace_observed"])
        self.assertFalse(result["qualifies_product"])
    def test_reject_success_async_wrong_fd_or_missing_terminal(self):
        for where,replacement in ((7,"sys_connect -> 0x0"),(7,"sys_connect -> 0xffffffffffffff8d"),
            (6,"sys_connect(fd: 3, uservaddr: 5678, addrlen: 10)"),(5,"sys_socket -> 0x3"),
            (0,"sys_socket(family: a, type: 80001, protocol: 0)"),(12,"sched_process_exit: comm=python3 pid=124 prio=120"),(8,"sys_close(fd: 3)")):
            rows=self.rows.copy();rows[where]=replacement
            with self.assertRaises(control.trace.Held):control.parse(self.raw(rows),123)
        with self.assertRaises(control.trace.Held):control.parse(self.raw(self.rows[:-1]),123)
    def test_loss_extra_connect_and_wrong_process_refused(self):
        for raw in (self.raw(self.rows,written=14),self.raw(self.rows[:-1]+self.rows[6:]),
                    self.raw(self.rows).replace("test-123","test-124",1),
                    self.raw(self.rows[:6]+["sys_dup(oldfd: 4)","sys_dup -> 0x5"]+self.rows[6:]),
                    self.raw(self.rows[:6]+["sys_close(fd: 4)","sys_close -> 0x0"]+self.rows[6:])):
            with self.assertRaises(control.trace.Held):control.parse(raw,123)
    def test_actual_guard_precedes_any_process_or_pipe(self):
        with patch.object(control.trace,"guest_guard",side_effect=control.trace.Held("held")),patch.object(control.os,"pipe") as pipe:
            with self.assertRaises(control.trace.Held):control.run("/not-a-guest")
            pipe.assert_not_called()

    def test_receipt_requires_native_loss_gate_and_boolean_shape(self):
        result=control.parse(self.raw(self.rows),123)
        self.assertNotIn("trace_loss_zero",result)
        with self.assertRaises(control.trace.Held):control.validate_result(result)
        result={**result,"trace_loss_zero":True}
        self.assertEqual(control.validate_result(result),result)
        for key in control.PROOF_FIELDS:
            with self.assertRaises(control.trace.Held):control.validate_result({**result,key:1})
        self.assertEqual(control.validate_result(control.held()),control.held())
        with self.assertRaises(control.trace.Held):control.validate_result({**control.held(),"trace_loss_zero":True})
