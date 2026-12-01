"""Internal attribute validation and its v1 compatibility boundary."""

import copy
import json
import unittest

from productbrain import attributes, proposals
from productbrain.vocabulary import ENTITIES

from test_proposals import bundle


class AttributeTests(unittest.TestCase):
    def test_all_entity_types_have_fields_and_no_defaults(self):
        self.assertEqual(set(attributes.ENTITY_ATTRIBUTES), {entry.id for entry in ENTITIES})
        samples = {
            "text": "Reported context",
            "window": {"start": "2025-01-01", "end": "2025-03-31"},
            "target": {"kind": "target", "value": 55, "unit": "percent"},
            "observed": {"kind": "observation", "value": 8, "unit": "count"},
            "estimate": {"kind": "estimate", "range": {"lower": 3, "upper": 5},
                         "unit": "percentage_points"},
            "assessment": "untested",
            "reference": "relay:D041#text",
            "unit": "count",
        }
        for entity, fields in attributes.ENTITY_ATTRIBUTES.items():
            with self.subTest(entity=entity):
                empty = {}
                attributes.validate_attributes(entity, empty)
                self.assertEqual(empty, {})
                values = {key: samples[kind] for key, kind in fields.items()}
                attributes.validate_attributes(entity, values)
                attributes.validate_attributes(entity, dict.fromkeys(fields))
        attributes.validate_attributes("entity", {})
        for entity, values in [
            ("entity", {"chosen_direction": "legacy"}),
            ("decision", {"method": "survey"}),
            ("event", {}),
            ("decision", []),
            ("assumption", {"assessment": "disproved"}),
            ("release", {"release_label": 2}),
            ("evidence", {"source_ref": "../private/file"}),
        ]:
            with self.subTest(entity=entity, values=values), self.assertRaises(ValueError):
                attributes.validate_attributes(entity, values)

    def test_scope_states_and_compound_relay_scope_roundtrip(self):
        scopes = [
            None,
            {"state": "unspecified"},
            {"state": "universal"},
            {"state": "restricted", "include": {
                "customer_segment": ["relay:operators", "relay:operator-pilots"],
                "product_area": ["workflow"],
                "platform": ["web"],
                "operating_context": ["Verified workspace and action-scoped credentials"],
            }, "exclude": {"plan": ["sandbox"]}},
            {"state": "restricted", "exclude": {"workflow": ["relay:preview"]}},
        ]
        for scope in scopes:
            with self.subTest(scope=scope):
                encoded = json.dumps(scope)
                attributes.validate_attributes("decision", {"chosen_direction": "Delegated Review"},
                                               applicability=json.loads(encoded))
                attributes.validate_applicability(scope)
                self.assertEqual(json.dumps(scope), encoded)
        self.assertEqual(len({json.dumps(scope) for scope in scopes}), len(scopes))

    def test_invalid_scopes(self):
        for scope in [
            {}, {"state": "all"},
            {"state": "universal", "exclude": {"plan": ["sandbox"]}},
            {"state": "unspecified", "include": {}},
            {"state": "restricted"}, {"state": "restricted", "include": {}},
            {"state": "restricted", "include": {"customer_segment": ["unresolved label"]}},
            {"state": "restricted", "include": {"cohort": []}},
            {"state": "restricted", "include": {"platform": "web"}},
            {"state": "restricted", "include": {"platform": ["Web Desktop"]}},
            {"state": "restricted", "include": {"platform": ["web", "web"]}},
            {"state": "restricted", "include": {"platform": ["web"]}, "exclude": {"platform": ["web"]}},
            {"state": "restricted", "include": {"invented_axis": ["x"]}},
        ]:
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                attributes.validate_applicability(scope)

    def test_relay_measurement_context_and_conflicts_are_preserved(self):
        audit = {"kind": "observation", "unit": "count", "denominator": 80,
                 "metric_ref": "relay:delays", "definition": "Fallback notice delayed over 10 minutes"}
        reports = [dict(audit, value=count, source_ref=f"relay:{source}#text")
                   for count, source in [(12, "D041"), (8, "D042"), (10, "D043")]]
        pilot = [
            {"kind": "observation", "unit": "count", "value": count, "denominator": population,
             "population": {"state": "restricted", "include": {"cohort": [label]}},
             "source_ref": "relay:D015#text", "limitations": "Inconclusive; invite latency differed"}
            for count, population, label in [(26, 59, "Treatment"), (21, 60, "Control")]
        ]
        baseline = {"kind": "baseline", "unit": "percent", "value": 40, "numerator": 400,
                    "denominator": 1000, "definition": "Seven-day activation",
                    "window": {"start": "2025-01-01", "end": "2025-01-31"}}
        later = dict(baseline, kind="observation", value=45, numerator=90, denominator=200,
                     definition="Thirty-day activation", window={"start": "2025-02-01", "end": "2025-02-28"})
        values = [*reports, *pilot, baseline, later]
        original = copy.deepcopy(values)
        for value in values:
            attributes.validate_attributes("outcome", {"measurement": value})
        self.assertEqual(values, original)
        self.assertEqual([report["value"] for report in reports], [12, 8, 10])
        self.assertNotEqual(baseline["window"], later["window"])
        self.assertNotEqual(baseline["denominator"], later["denominator"])

    def test_missing_and_reported_value_kinds(self):
        target = {"kind": "target", "unit": "percent", "value": 55, "source_ref": "relay:D050#text"}
        estimate = {"kind": "estimate", "unit": "percentage_points", "range": {"lower": 3, "upper": 5}}
        unknown = {"kind": "unknown", "value": None, "limitations": "No sizing estimate in D047"}
        observed = {"kind": "observation", "unit": "count", "value": 31, "denominator": 57,
                    "source_ref": "relay:D077#text"}
        attributes.validate_attributes("objective", {"target": target})
        for values in ({}, {"effort": None}, {"effort": unknown}, {"expected_benefit": estimate}):
            before = copy.deepcopy(values)
            attributes.validate_attributes("opportunity", values)
            self.assertEqual(values, before)
        attributes.validate_attributes("outcome", {"measurement": observed})
        attributes.validate_measurement({"kind": "observation", "value": 43, "unit": "percent",
                                         "confidence_interval": {"lower": 39, "upper": 47, "level_percent": 95}})
        attributes.validate_measurement({"kind": "observation", "value": 0, "unit": "seconds"})
        attributes.validate_measurement({"kind": "observation", "value": 1.5, "unit": "ratio",
                                         "numerator": 3, "denominator": 2})
        attributes.validate_measurement({"kind": "estimate", "value": 150, "unit": "currency", "currency": "USD"})
        for entity, fields in [
            ("outcome", {"measurement": target}), ("outcome", {"measurement": estimate}),
            ("objective", {"target": observed}), ("opportunity", {"effort": observed}),
            ("decision", {"supporting_assumption": "Duplicated reasoning"}),
        ]:
            with self.subTest(entity=entity, fields=fields), self.assertRaises(ValueError):
                attributes.validate_attributes(entity, fields)

    def test_invalid_measurements(self):
        base = {"kind": "observation", "unit": "percent", "value": 40}
        for changes in [
            {"kind": "unknown"}, {"kind": "actual"}, {"unit": "apples"}, {"unit": None},
            {"value": False}, {"value": "40"}, {"value": float("nan")}, {"value": 101},
            {"value": None}, {"range": {"lower": 30, "upper": 45}},
            {"value": None, "range": {"lower": 70, "upper": 30}},
            {"confidence_interval": {"lower": 20, "upper": 70, "level_percent": 0}},
            {"numerator": -1}, {"denominator": -5}, {"denominator": 0}, {"denominator": 2, "numerator": 3},
            {"unit": "hours", "denominator": 3}, {"unit": "currency"}, {"currency": "USD"},
            {"source_ref": "../notes"}, {"metric_ref": 12},
            {"window": {"start": "2025-02-30", "end": "2025-03-01"}},
            {"window": {"start": "2025-02-01", "end": "2025-01-01"}},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                attributes.validate_measurement(base | changes)

    def test_relay_unknown_scope_and_decision_context_stay_separate(self):
        # D068 has neither attribution nor effective date. Its text is usable
        # without asserting applicability or populating a date.
        finding = {"finding": "An unidentified workspace owner requested exports without role labels"}
        attributes.validate_attributes("observation", finding, applicability={"state": "unspecified"})
        self.assertEqual(set(finding), {"finding"})
        # D014 and D054 are contextual alternative dispositions, not persisted
        # strings copied into the chosen direction.
        for decision in ("Require manual production access review", "Fund Access Log this quarter"):
            attributes.validate_attributes("decision", {"chosen_direction": decision})
        with self.assertRaises(ValueError):
            attributes.validate_attributes("decision", {"alternatives": ["Deferred delegation"]})
        # D031 supplies incomparable day-count windows but no exact endpoints.
        # Preserve the limitation rather than inventing window boundaries.
        result = {"kind": "observation", "value": 11, "unit": "hours",
                  "source_ref": "relay:D031#text",
                  "limitations": "14 days for five selected operators; April series used 30 days and a different population"}
        attributes.validate_attributes("outcome", {"measurement": result})
        self.assertNotIn("window", result)

    def test_v1_does_not_accept_internal_fields(self):
        proposal = bundle()
        self.assertEqual(proposals.validate(proposal)["status"], "ok")
        proposal["entities"][0]["attributes"] = {"chosen_direction": "Defer"}
        self.assertEqual(proposals.validate(proposal)["status"], "error")
