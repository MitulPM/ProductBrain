from dataclasses import replace
import unittest

from engine.python.reconsideration_rules import Aggregate, Basis, Rule, Watch, evaluate


class ReconsiderationRules(unittest.TestCase):
    def setUp(self):
        basis = Basis("fixture","firline","guest-engagement","v2","pilot","eligible-v1","fixture-source",
                      "count","epoch","complete-day",86400,0,10)
        self.rule = Rule("rule",basis,"decision-v4","approved-control","gt",100,"lte",100)
        self.state = Watch(self.rule.fingerprint)

    def sample(self, i, value, **changes):
        raw = Aggregate(self.rule.basis,i*86400,(i+1)*86400,(i+1)*86400,True,False,value,33,f"{i+1:064x}")
        return replace(raw,**changes)

    def run_approved(self, state, sample, rule=None, **override):
        kwargs = dict(enabled=True,approved=lambda r:r==self.rule,permitted=lambda s:True,now=1_000_000)
        kwargs.update(override)
        return evaluate(state,rule or self.rule,sample,**kwargs)

    def test_two_episodes_and_no_policy_change(self):
        state = self.state
        statuses=[]
        for i,value in enumerate([100,140,160,90,105]):
            out = self.run_approved(state,self.sample(i,value))
            self.assertFalse(out["policy_changed"])
            state=out["watch"]
            statuses.append(out["status"])
        self.assertEqual(statuses,["baseline-recorded","open","still-open","reset","open"])
        self.assertEqual([e.state for e in state.events],["open","reset","open"])
        self.assertEqual(state.events[0].episode,state.events[1].episode)
        self.assertNotEqual(state.events[0].episode,state.events[2].episode)
        self.assertEqual({e.reasoning_ref for e in state.events},{"approved-control"})

    def test_incomplete_missing_suppressed_and_mismatched_never_mutate(self):
        baseline=self.run_approved(self.state,self.sample(0,100))["watch"]
        for change in (dict(complete=False),dict(suppressed=True),dict(denominator=None),
                       dict(basis=replace(self.rule.basis,cohort="enterprise"))):
            self.assertEqual(self.run_approved(baseline,self.sample(1,140,**change))["watch"],baseline)
        active=self.run_approved(baseline,self.sample(1,140))["watch"]
        for invalid in (None,self.sample(2,90,complete=False),self.sample(2,90,suppressed=True)):
            self.assertEqual(self.run_approved(active,invalid)["watch"],active)

    def test_duplicate_correction_and_scope_change_preserve_receipts(self):
        baseline=self.run_approved(self.state,self.sample(0,100))["watch"]
        opened=self.run_approved(baseline,self.sample(1,140))["watch"]
        self.assertEqual(self.run_approved(opened,self.sample(1,140))["status"],"duplicate")
        self.assertEqual(self.run_approved(opened,self.sample(1,90,proof="9"*64))["status"],"review-required")
        self.assertEqual(self.run_approved(opened,self.sample(2,90),enabled=False)["watch"],opened)
        self.assertEqual(self.run_approved(opened,self.sample(2,90),permitted=lambda s:False)["watch"],opened)
        self.assertEqual(self.run_approved(opened,self.sample(2,90),replace(self.rule,threshold=120))["watch"],opened)
