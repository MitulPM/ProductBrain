from dataclasses import replace
import unittest

from engine.python.claim_conflict import Claim, Proof, compare_claims
from engine.python.evidence_provenance import PassageKey


class ClaimConflict(unittest.TestCase):
    def setUp(self):
        self.a = Claim("P","guest_comment","r1",frozenset({"annual"}),"2026-01-01T00:00:00Z",
                       "2026-02-01T00:00:00Z","2026-01-10T00:00:00Z","observed behavior",True,
                       PassageKey("original-a#text",1,2))
        self.b = replace(self.a,revision="r2",polarity=False,passage=PassageKey("original-b#text",3,3))

    def compare(self, left=None, right=None, *, verify=None, enabled=True):
        return compare_claims("P",left or self.a,right or self.b,known_at="2026-02-01T00:00:00Z",
                              verify=verify or (lambda p,r,x: Proof("observation","one-origin")),enabled=enabled)

    def test_same_audience_opposite_claim_asks_without_ranking(self):
        result = self.compare()
        self.assertEqual(result["state"],"open_question")
        self.assertEqual(result["next"],"prepare_review_only")
        self.assertEqual(result["source_independence"],"shared")
        self.assertEqual([x["reference"] for x in result["passages"]],["original-a#text","original-b#text"])
        self.assertIsNone(result["ranking"])
        self.assertFalse(result["policy_changed"])
        self.assertEqual(result,self.compare(self.b,self.a))

    def test_context_is_never_a_conflict(self):
        for alt in (replace(self.b,cohort=frozenset({"enterprise"})),
                    replace(self.b,unit="monthly count"),
                    replace(self.b,predicate="guest_view"),
                    replace(self.b,start="2026-02-01T00:00:00Z",end="2026-03-01T00:00:00Z")):
            result = self.compare(right=alt)
            self.assertEqual(result["state"],"different_context")
            self.assertIsNone(result["next"])

    def test_sparse_and_fallback(self):
        result = self.compare(right=replace(self.b,cohort=None),verify=lambda *x: Proof("observation",None))
        self.assertEqual(result["state"],"unresolved")
        self.assertEqual(result["source_independence"],"unknown")
        fallback = self.compare(enabled=False)
        self.assertEqual(fallback["state"],"unranked")
        self.assertEqual(len(fallback["passages"]),2)
        self.assertNotIn("comparison",fallback)

    def test_deny_before_output(self):
        for change in (dict(product="other"),dict(recorded="2026-02-02T00:00:00Z")):
            self.assertEqual(self.compare(right=replace(self.b,**change),
                verify=lambda *x:self.fail("foreign or future input reached verifier")),{"state":"unavailable"})
        self.assertEqual(self.compare(verify=lambda p,r,x: Proof("check","origin") if r=="r1" else None),
                         {"state":"unavailable"})

    def test_accepted_and_observed_roles_remain_distinct(self):
        r = self.compare(verify=lambda p,r,x: Proof("approved_rule" if r=="r1" else "observation",r))
        self.assertEqual(r["source_independence"],"distinct_recorded_origins")
        self.assertEqual([x["authority"] for x in r["passages"]],["approved_rule","observation"])
        self.assertIsNone(r["ranking"])
