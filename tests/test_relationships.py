"""Internal relationship semantics and the published v1 boundary."""
import unittest

from productbrain import proposals, relationships as rel
from productbrain.vocabulary import PREDICATES

from test_proposals import bundle

ALL = {"state": "universal"}
UNKNOWN = {"state": "unspecified"}
DOMAINS = {"customer_segment": ("small", "mid", "enterprise"), "platform": ("web", "mobile")}


def restricted(**conditions):
    return {"state": "restricted", "include": conditions}


class RelationshipTests(unittest.TestCase):
    def test_all_predicates_declare_semantics_without_changing_v1(self):
        self.assertEqual(set(rel.PREDICATE_BY_ID), proposals.RELATION_TYPES)
        self.assertEqual(len(PREDICATES), 14)
        for entry in PREDICATES:
            with self.subTest(predicate=entry.id):
                self.assertTrue(entry.direction and entry.inverse_label and entry.description)
                self.assertTrue(set(entry.preferred_subjects + entry.preferred_objects) <= rel.ENTITY_IDS)
                self.assertIn(entry.scope_policy, {"shared", "comparable", "cross_scope"})
        self.assertEqual(rel.PREDICATE_BY_ID["DEPENDS_ON"].path_role, "dependency_path")
        self.assertEqual(rel.PREDICATE_BY_ID["CONTRADICTS"].symmetry, "symmetric_conflict")
        self.assertEqual(rel.PREDICATE_BY_ID["RELATES_TO"].path_role, "association_only")

    def test_compatibility_is_contextual_and_directional(self):
        for predicate, subject, object_, expected in [
            ("DEPENDS_ON", "decision", "requirement", "preferred"),
            ("SUPPORTS", "observation", "assumption", "preferred"),
            ("SUPPORTS", "assumption", "observation", "requires_clarification"),
            ("MEASURES", "metric", "objective", "preferred"),
            ("VALIDATES", "experiment", "hypothesis", "preferred"),
            ("CONTRADICTS", "outcome", "hypothesis", "preferred"),
            ("DERIVED_FROM", "requirement", "decision", "preferred"),
            ("ADDRESSES", "opportunity", "problem", "preferred"),
            ("RELATES_TO", "team", "strategy", "permitted"),
            ("SUPERSEDES", "feature", "segment", "incompatible"),
            ("SUPPORTS", "entity", "assumption", "requires_clarification"),
            ("CUSTOM_SIGNAL", "entity", "entity", "requires_clarification"),
        ]:
            with self.subTest(predicate=predicate, subject=subject):
                self.assertEqual(rel.endpoint_compatibility(predicate, subject, object_).classification, expected)

    def test_strict_candidate_and_legacy_proposal_boundary(self):
        decision = ("relay:delegation", "decision")
        prerequisite = ("relay:credentials", "requirement")
        self.assertEqual(rel.validate_relationship("DEPENDS_ON", decision, prerequisite,
                                                  epistemic_status="inferred").classification, "preferred")
        self.assertEqual(rel.validate_relationship("DEPENDS_ON", prerequisite, decision,
                                                  epistemic_status="inferred").classification, "preferred")
        for predicate, subject, object_, status, refs in [
            ("SUPERSEDES", decision, prerequisite, "inferred", ()),
            ("TESTS", decision, prerequisite, "inferred", ()),
            ("DEPENDS_ON", decision, decision, "inferred", ()),
            ("DEPENDS_ON", ("../x", "entity"), prerequisite, "inferred", ()),
            ("DEPENDS_ON", decision, prerequisite, "accepted", ()),
            ("DEPENDS_ON", decision, prerequisite, "source_explicit", ()),
            ("DEPENDS_ON", decision, prerequisite, "source_explicit", ("relay:D027", "relay:D027")),
        ]:
            with self.subTest(predicate=predicate, status=status, refs=refs), self.assertRaises(ValueError):
                rel.validate_relationship(predicate, subject, object_, epistemic_status=status, evidence_refs=refs)
        self.assertEqual(rel.validate_relationship("DEPENDS_ON", decision, prerequisite,
                                                  epistemic_status="source_explicit",
                                                  evidence_refs=["relay:D027", "relay:D028"]).classification, "preferred")
        self.assertEqual(proposals.validate(bundle())["status"], "ok")

    def test_scope_outcomes_and_directional_containment(self):
        small = restricted(customer_segment=["small"])
        enterprise = restricted(customer_segment=["enterprise"])
        mid_small = restricted(customer_segment=["small", "mid"])
        mid_enterprise = restricted(customer_segment=["mid", "enterprise"])
        for a, b, domains, expected in [
            (ALL, ALL, None, rel.ScopeResult("equivalent")),
            (small, small, None, rel.ScopeResult("equivalent")),
            (small, ALL, None, rel.ScopeResult("contained", "left_in_right")),
            (mid_small, small, DOMAINS, rel.ScopeResult("contained", "right_in_left")),
            (small, enterprise, DOMAINS, rel.ScopeResult("disjoint")),
            (small, enterprise, None, rel.ScopeResult("incomparable")),
            (mid_small, mid_enterprise, DOMAINS, rel.ScopeResult("overlapping")),
            (UNKNOWN, small, DOMAINS, rel.ScopeResult("unknown")),
            (None, ALL, None, rel.ScopeResult("unknown")),
        ]:
            with self.subTest(a=a, b=b, domains=domains):
                self.assertEqual(rel.compare_scopes(a, b, domains=domains), expected)

    def test_compound_exclusions_and_unknown_dependence(self):
        small = restricted(customer_segment=["small"])
        enterprise = restricted(customer_segment=["enterprise"])
        web = restricted(platform=["web"])
        combined = restricted(customer_segment=["small", "mid"], platform=["web"])
        no_mid = {"state": "restricted", "exclude": {"customer_segment": ["mid"]}}
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", small, ALL, ALL).conditions,
                         (("customer_segment", ("small",), ()),))
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", ALL, small, ALL).status, "restricted")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", ALL, ALL, ALL).status, "universal")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", small, ALL, enterprise,
                                                domains=DOMAINS).status, "disjoint")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", small, enterprise, ALL,
                                                domains=DOMAINS).status, "disjoint")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", UNKNOWN, ALL, small).status, "unknown")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", ALL, UNKNOWN, ALL).status, "unknown")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", small, small, small).status, "restricted")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", combined, no_mid, web,
                                                domains=DOMAINS, independent_axes=True).conditions,
                         (("customer_segment", ("small",), ()), ("platform", ("web",), ())))
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", small, web, ALL,
                                                domains=DOMAINS).status, "incomparable")
        self.assertEqual(rel.relationship_scope("DERIVED_FROM", small, ALL, enterprise,
                                                domains=DOMAINS).status, "cross_scope")

    def test_relay_scoped_supersession_and_conflict_are_distinct(self):
        # D028 names a compound envelope. D013 covers operators generally.
        eligible = restricted(customer_segment=["relay:operators"],
                              operating_context=["Scoped connector credentials"])
        original = restricted(customer_segment=["relay:operators"])
        result = rel.relationship_scope("SUPERSEDES", eligible, eligible, original)
        self.assertEqual(result.status, "restricted")
        self.assertEqual({axis for axis, _, _ in result.conditions}, {"customer_segment", "operating_context"})
        # D042/D043 have matching stated scope; matching scope alone does not
        # validate a contradiction, so the helper returns scope only.
        self.assertEqual(rel.relationship_scope("CONTRADICTS", original, original, original).status, "restricted")
        self.assertEqual(rel.relationship_scope("CONTRADICTS", original, UNKNOWN, original).status, "unknown")
        self.assertEqual(rel.PREDICATE_BY_ID["CONTRADICTS"].scope_policy, "comparable")
        self.assertEqual(rel.PREDICATE_BY_ID["SUPERSEDES"].inverse_label, "Superseded by")
        self.assertNotIn("SUPERSEDED_BY", proposals.RELATION_TYPES)

    def test_three_way_overlap_and_invalid_domains(self):
        scopes = [restricted(customer_segment=items) for items in
                  (["small", "mid"], ["mid", "enterprise"], ["small", "enterprise"])]
        self.assertEqual(rel.compare_scopes(*scopes[:2], domains=DOMAINS).status, "overlapping")
        self.assertEqual(rel.relationship_scope("DEPENDS_ON", *scopes, domains=DOMAINS).status, "disjoint")
        with self.assertRaisesRegex(ValueError, "outside the declared domain"):
            rel.compare_scopes(scopes[0], ALL, domains={"customer_segment": ("small",)})
        with self.assertRaisesRegex(ValueError, "explicit finite domain"):
            rel.compare_scopes(scopes[0], ALL, domains={"customer_segment": "small"})
