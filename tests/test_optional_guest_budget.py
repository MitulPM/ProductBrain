import unittest
from pathlib import Path
from scripts.b1_guest_suspend import optional_guest_budget as budget

class OptionalGuestBudget(unittest.TestCase):
    def test_actual_42m_reserves_gui_not_another_vm(self):
        self.assertEqual(budget.plan(0,42*60,'success'),('prerequisites',180))
        self.assertEqual(budget.plan(0,42*60,'failure'),('packaged',840))
        self.assertLessEqual(42*60+180+budget.GUI_MIN+budget.RESERVE+budget.TRANSITION,budget.JOB)
    def test_both_minima_and_transition(self):
        edge=budget.JOB-budget.RESERVE-budget.GUI_MIN-budget.TRANSITION-budget.PACKAGE_MIN
        self.assertEqual(budget.plan(0,edge,'success'),('packaged',600))
        self.assertEqual(budget.plan(0,edge+1,'success'),('prerequisites',180))
        self.assertEqual(budget.plan(0,edge-240,'success'),('packaged',840))
        for elapsed in range(0,budget.JOB+1):
            mode,cap=budget.plan(0,elapsed,'success')
            if mode!='held':
                self.assertLessEqual(elapsed+cap+budget.GUI_MIN+budget.RESERVE+budget.TRANSITION,budget.JOB)
            if mode=='prerequisites':self.assertTrue(120<=cap<=180)
            if mode=='packaged':self.assertTrue(600<=cap<=840)
    def test_too_late_invalid_or_failure_budget(self):
        self.assertEqual(budget.plan(0,49*60,'success'),('held',0))
        self.assertEqual(budget.plan(1,0,'success'),('held',0))
        self.assertEqual(budget.plan(0,0,'cancelled'),('held',0))
        self.assertEqual(budget.plan(0,51*60,'failure'),('held',0))
    def test_exact_one_stock_acquisition_and_no_vm_on_preparation(self):
        root=Path(__file__).resolve().parents[1]
        wrapper=(root/'scripts/b1_guest_suspend/run_packaged_preview.sh').read_text()
        self.assertEqual(wrapper.count('sudo apt-get "${options[@]}" install'),1)
        install=wrapper.index('dpkg-query -W "${packages[@]}"')
        held=wrapper.index("echo 'state=held_gui_priority'",install)
        launch=wrapper.index('timeout --kill-after=5s 9m python3',held)
        self.assertIn('exit 0',wrapper[held:launch])
        self.assertIn('reserve=$((720+255))',wrapper)
        workflow=(root/'.github/workflows/desktop-linux.yml').read_text()
        self.assertIn('timeout-minutes: 64',workflow)
        self.assertIn("steps.installed_verify.outputs.optional_artifact_ready == '1'",workflow)
