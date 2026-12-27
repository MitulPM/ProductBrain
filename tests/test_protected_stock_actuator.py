import unittest
from unittest import mock
from scripts.b1_guest_suspend import protected_stock_actuator as probe
from scripts.b1_guest_suspend import protected_recipient_service as service

class StockActuator(unittest.TestCase):
    def test_guard_holds_before_mutation(self):
        with mock.patch.object(service,'stock_guest_guard',side_effect=service.Held),mock.patch.object(probe.root,'create_directory',side_effect=AssertionError):
            with self.assertRaises(service.Held):probe.run()

    def test_distinct_stock_only_argv_and_receipt(self):
        argv=probe.argv()
        self.assertIn('--unit='+probe.UNIT,argv)
        self.assertIn('--property=PrivateNetwork=yes',argv)
        self.assertIn('--property=RestrictAddressFamilies=AF_UNIX',argv)
        self.assertEqual(argv[-1],str(probe.CHILD))
        self.assertFalse(probe.RESULT['qualifies_recipient'])
        self.assertFalse(probe.RESULT['qualifies_product'])
        self.assertFalse(probe.RESULT['codex_startup_bound'])
        with self.assertRaises(service.Held):service.qualified_launch_argv()

    def test_absent_only(self):
        row={'MainPID':'0','ActiveState':'inactive','ControlGroup':'','InvocationID':'','LoadState':'not-found'}
        self.assertTrue(probe.absent(row))
        self.assertFalse(probe.absent({**row,'MainPID':'1'}))
        self.assertFalse(probe.absent({**row,'LoadState':'loaded'}))

    def test_exact_unit_failure_status_projection_no_raw_info(self):
        row={"LoadState":"loaded","ActiveState":"failed","InvocationID":"a"*32,
             "Result":"exit-code","ExecMainCode":"1","ExecMainStatus":"226"}
        encode=lambda v:("\n".join(k+"="+value for k,value in v.items())+"\n").encode()
        self.assertEqual(probe.failure_stage(encode(row)),"systemd_namespace")
        self.assertEqual(probe.failure_stage(encode({**row,"ExecMainStatus":"217"})),"systemd_user")
        self.assertEqual(probe.failure_stage(encode({**row,"ExecMainStatus":"3"})),"systemd_child_exit")
        with self.assertRaises(service.Held):probe.failure_stage(encode({**row,"InvocationID":"0"*32}))
        with self.assertRaises(service.Held):probe.failure_stage(encode({**row,"extra":"/private/path"}))
