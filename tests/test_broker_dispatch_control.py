import unittest
from scripts.b1_guest_suspend.broker_dispatch_control import BUS, reconcile


class ControlReconcileTest(unittest.TestCase):
    def test_exact_and_missing_duplicate_foreign(self):
        expected = [(":1.2", 4, BUS, ":1.3"), (":1.2", 5, ":1.3", ":1.3")]
        rows = [("call", ":1.2", BUS, 4), ("reply", ":1.3", ":1.2", 4),
                ("call", ":1.2", ":1.3", 5), ("reply", ":1.3", ":1.2", 5)]
        self.assertTrue(reconcile(rows, expected))
        self.assertFalse(reconcile(rows[:-1], expected))
        self.assertFalse(reconcile(rows + [rows[-1]], expected))
        self.assertFalse(reconcile(rows[:-1] + [("reply", ":1.4", ":1.2", 5)], expected))
        self.assertFalse(reconcile(rows, [expected[0], (":1.2", 5, ":1.4", ":1.4")]))
