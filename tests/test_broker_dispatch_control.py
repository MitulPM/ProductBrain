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

    def test_stage_fixed_no_raw_values(self):
        from scripts.b1_guest_suspend.broker_dispatch_control import Stage,Held
        stage=Stage("first_activation_request")
        self.assertEqual(stage.result("service_ready"),
                         {"state":"held","stage":"first_activation_request","service_stage":"service_ready"})
        self.assertEqual(stage.result("SECRET PATH"),{"state":"held","stage":"first_activation_request","service_stage":"invalid"})
        with self.assertRaises(Held):
            stage.set("SECRET PATH")

    def test_service_stage_file_bounded_and_no_symlink(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.b1_guest_suspend.broker_dispatch_control import last_service_stage
        with TemporaryDirectory() as folder:
            root=Path(folder);path=root/"service-stage"
            self.assertEqual(last_service_stage(root),"none")
            path.write_text("service_connect\nservice_ready\n");path.chmod(0o600)
            self.assertEqual(last_service_stage(root),"service_ready")
            path.write_text("PRIVATE PATH\n")
            self.assertEqual(last_service_stage(root),"invalid")
            path.unlink();path.symlink_to("/dev/null")
            self.assertEqual(last_service_stage(root),"invalid")
