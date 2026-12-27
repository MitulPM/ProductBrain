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
