import json
import unittest

from engine.python.product_projection import CANONICAL, DIMENSIONS, PERSPECTIVES, ScopedRecord, View, project


class ProjectionTests(unittest.TestCase):
    def test_exact_legacy_vocabulary_maps_to_all_eight_dimensions(self):
        vocabulary = """product strategy objective persona segment user_segment journey need pain_point
            problem opportunity decision assumption hypothesis source_document evidence observation feature
            initiative requirement experiment metric outcome team workflow risk release"""
        self.assertEqual(CANONICAL, set(vocabulary.split()))
        self.assertEqual(len(CANONICAL), 27)
        self.assertEqual(tuple(DIMENSIONS), ("identity","customer","behavior","intent","reasoning",
                                             "evidence","execution","performance"))

    def test_observed_request_does_not_create_policy_or_verified_behavior(self):
        request = ScopedRecord("product-a", "r1", "v1", "observation", "Can we add free guests?",
                               observations=(View("r17#text", "Reported by one customer"),))
        result = project([request], "product-a", "request-a")
        row = result["dimensions"]["evidence"][0]
        self.assertEqual(row["perspectives"]["observed"]["state"], "present")
        for perspective in ("intended","implemented","verified","measured"):
            self.assertEqual(row["perspectives"][perspective], {"state":"missing","evidence":[]})
        self.assertEqual(result["dimensions"]["behavior"], [])
        self.assertEqual(result["dimensions"]["intent"], [])

    def test_rich_and_sparse_same_names_keep_independent_proof(self):
        first = ScopedRecord("product-a", "a", "1", "feature", "Guest comments",
            approved_intent=(View("receipt-1", "Keep existing rights"),),
            implementation=(View("build-4", "New guest role added"),),
            checks=(View("check-7", "Paid-seat side effect failed"),),
            measurement=(View("metric-9", "20 sessions in selected cohort"),))
        other = ScopedRecord("product-b", "b-hidden", "2", "feature", "Guest comments",
                             observations=(View("b-origin", "Other product only"),))
        result = project([first, other], "product-a", "request-a")
        assert "b-hidden" not in json.dumps(result)
        self.assertEqual(len(result["dimensions"]["behavior"]), 1)
        perspectives = result["dimensions"]["behavior"][0]["perspectives"]
        self.assertEqual(set(perspectives), set(PERSPECTIVES))
        self.assertEqual(perspectives["observed"]["state"], "missing")
        self.assertEqual(perspectives["verified"]["evidence"][0]["text"], "Paid-seat side effect failed")
        self.assertEqual(perspectives["measured"]["evidence"][0]["ref"], "metric-9")
        second = project([first, other], "product-b", "request-b")
        self.assertEqual(second["request"], "request-b")
        assert "Keep existing rights" not in json.dumps(second)

    def test_missing_conflicting_stale_and_inapplicable_are_distinct(self):
        record = ScopedRecord("a", "x", "1", "feature", "Guest comments",
            approved_intent=(View("receipt", "Competing approved conditions", "conflicting"),),
            checks=(View("old-build", "Only an earlier build was tested", "stale"),),
            measurement=(View("definition", "Not applicable to this segment", "inapplicable"),))
        result = project((record,), "a", "load")["dimensions"]["behavior"][0]["perspectives"]
        self.assertEqual([result[k]["state"] for k in PERSPECTIVES],
                         ["missing","conflicting","missing","stale","inapplicable"])

    def test_prior_reader_gets_only_selected_scope(self):
        active = ScopedRecord("a", "visible", "1", "feature", "Name")
        hidden = ScopedRecord("b", "hidden", "1", "feature", "Name")
        outcome = project((active, hidden), "a", "load-1", mode="previous",
                          legacy_reader=lambda product, revision, rows:(product, revision, rows))
        self.assertEqual(outcome, ("a", "load-1", (active,)))
