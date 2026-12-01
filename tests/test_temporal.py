"""Pure PB-006 semantic tests with Relay development and illustrative data."""
from dataclasses import replace
from datetime import date, datetime
import unittest

from productbrain.temporal import (
    OPEN, UNKNOWN, Interval, Replacement, Revision, View, historical_eligibility,
    interval_contains, interval_overlap, recorded_by, replacement_at,
    replacements_at, select_revision, supplied_cycle, validate_lifecycle,
)

ALL = {"state": "universal"}
SMALL = {"state": "restricted", "include": {"customer_segment": ["small"]}}
ENTERPRISE = {"state": "restricted", "include": {"customer_segment": ["enterprise"]}}
DOMAINS = {"customer_segment": ("small", "enterprise", "mid")}


def day(value):
    return date.fromisoformat(value)


def instant(value):
    return datetime.fromisoformat(value)


def window(start, end=None):
    return Interval("day", day(start), OPEN if end is None else day(end))


def revision(identity, effective, recorded, scope=ALL, **options):
    return Revision("relay", identity, options.pop("revision", identity), effective,
                    instant(recorded), scope, options.pop("review", "accepted"),
                    options.pop("entity_type", "decision"), **options)


def view(effective="2024-07-15", cutoff="2024-08-10", scope=ALL):
    return View("relay", day(effective), day(cutoff), scope)


def edge(scope=SMALL):
    older = revision("manual", window("2024-04-03"), "2024-04-03T12:00:00Z")
    newer = revision("delegated", window("2024-07-15"), "2024-07-01T12:00:00Z", scope)
    return Replacement(newer, older, window("2024-07-15"), instant("2024-07-08T12:00:00Z"),
                       scope, ("relay:D028#text",), "accepted", "source_explicit")


class TemporalTests(unittest.TestCase):
    def test_exact_boundaries_events_and_adjacent_intervals(self):
        left = window("2024-04-01", "2024-05-01")
        right = window("2024-05-01")
        event = Interval("day", day("2024-05-01"), event=True)
        self.assertEqual(left.at(day("2024-04-01")), "yes")
        self.assertEqual(left.at(day("2024-05-01")), "no")
        self.assertEqual(right.at(day("2024-05-01")), "yes")
        self.assertEqual(interval_overlap(left, right), "no")
        self.assertEqual(interval_overlap(event, right), "yes")
        self.assertEqual(interval_contains(right, event), "yes")
        self.assertEqual(interval_contains(event, right), "no")
        self.assertEqual(interval_contains(window("2024-04-01"), left), "yes")

    def test_unknown_vs_open_and_invalid_precision(self):
        self.assertEqual(Interval("day").at(day("2024-04-01")), "unknown")
        self.assertEqual(Interval("day", OPEN, OPEN).at(day("2024-04-01")), "yes")
        self.assertEqual(Interval("day", UNKNOWN, day("2024-04-01")).at(day("2024-04-01")), "no")
        self.assertEqual(interval_overlap(Interval("day"), window("2024-04-01")), "unknown")
        self.assertEqual(interval_contains(window("2024-04-01"), Interval("day")), "unknown")
        for args in [
            ("month",), ("day", "2024-03"), ("day", "2024-02-30"),
            ("day", day("2024-04-02"), day("2024-04-01")),
            ("day", day("2024-04-01"), day("2024-04-01")),
            ("instant", instant("2024-04-01T00:00:00")),
            ("day", OPEN, UNKNOWN, True),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Interval(*args)
        utc = Interval("instant", instant("2024-04-01T02:00:00+02:00"), OPEN)
        self.assertEqual(utc.start, instant("2024-04-01T00:00:00Z"))
        self.assertEqual(interval_overlap(utc, window("2024-04-01")), "incomparable")

    def test_relay_late_evidence_and_unknown_date(self):
        interview = revision("D030", Interval("day", day("2024-05-06"), event=True),
                             "2024-08-09T10:00:00Z", entity_type="observation")
        self.assertEqual(historical_eligibility(interview, view("2024-05-06", "2024-07-15")), "ineligible")
        self.assertEqual(historical_eligibility(interview, view("2024-05-06", "2024-08-10")), "eligible")
        undated = replace(interview, identity="D068", effective=Interval("day"))
        self.assertEqual(historical_eligibility(undated, view()), "unknown")
        self.assertEqual(recorded_by(instant("2024-05-01T00:00:00+02:00"), day("2024-04-30")), "yes")
        self.assertEqual(recorded_by(instant("2024-05-01T00:00:01Z"), instant("2024-05-01T00:00:00Z")), "no")

    def test_explicit_revision_lineage_and_competing_revisions(self):
        first = revision("audit", window("2024-10-07"), "2024-10-07T12:00:00Z", revision="D041")
        correction = replace(first, previous="D041", revision="D042",
                             recorded_at=instant("2024-11-12T12:00:00Z"))
        competing = replace(correction, revision="other-audit")
        earlier = view("2024-10-07", "2024-10-31")
        later = view("2024-10-07", "2024-11-30")
        self.assertEqual(select_revision([correction, first], earlier), ("eligible", first))
        self.assertEqual(select_revision([correction, first], later), ("eligible", correction))
        self.assertEqual(select_revision([competing, correction, first], later), ("ambiguous", None))
        self.assertEqual(select_revision([replace(correction, effective=Interval("day")), first], later),
                         ("unknown", None))
        with self.assertRaises(ValueError):
            select_revision([first, replace(competing, identity="independent-D043")], later)
        with self.assertRaises(ValueError):
            select_revision([replace(first, previous="D042"), correction], later)

    def test_scoped_and_future_effective_replacement(self):
        candidate = edge()
        self.assertEqual(replacement_at(candidate, view(scope=SMALL), domains=DOMAINS), "fully_replaced")
        self.assertEqual(replacement_at(candidate, view(scope=ENTERPRISE), domains=DOMAINS), "unaffected")
        self.assertEqual(replacement_at(candidate, view(), domains=DOMAINS), "partially_replaced")
        self.assertEqual(replacement_at(candidate, view(scope=None), domains=DOMAINS), "unknown")
        self.assertEqual(replacement_at(replace(candidate, scope=None), view(), domains=DOMAINS), "unknown")
        self.assertEqual(replacement_at(candidate, view("2024-07-14"), domains=DOMAINS), "not_yet_effective")
        self.assertEqual(replacement_at(candidate, view(cutoff="2024-07-07"), domains=DOMAINS), "not_yet_recorded")
        for invalid in [
            replace(candidate, epistemic="inferred"), replace(candidate, evidence=()),
            replace(candidate, evidence=("../report",)),
            replace(candidate, review="proposed"), replace(candidate, predicate="CONTRADICTS"),
            replace(candidate, newer=replace(candidate.newer, entity_type="feature")),
        ]:
            self.assertEqual(replacement_at(invalid, view(), domains=DOMAINS), "unknown")

    def test_competition_expiry_withdrawal_and_explicit_reinstatement(self):
        a = edge()
        b = edge(ENTERPRISE)
        b = replace(b, newer=replace(b.newer, identity="enterprise-policy"))
        self.assertEqual(replacements_at([a, b], view(), domains=DOMAINS),
                         ("resolved", ("partially_replaced", "partially_replaced")))
        conflict = replace(a, newer=replace(a.newer, identity="competing"),
                           recorded_at=instant("2024-08-01T12:00:00Z"))
        self.assertEqual(replacements_at([a, conflict], view(), domains=DOMAINS)[0], "ambiguous")
        expired = replace(a, effective=window("2024-07-15", "2024-08-01"))
        withdrawn = replace(a, withdrawn_at=instant("2024-08-01T12:00:00Z"))
        august = view("2024-08-01", scope=SMALL)
        self.assertEqual(replacement_at(expired, august, domains=DOMAINS), "unknown")
        self.assertEqual(replacement_at(withdrawn, august, domains=DOMAINS), "unknown")
        self.assertEqual(replacement_at(withdrawn, view(scope=SMALL), domains=DOMAINS), "unknown")
        reinstated = replace(a, newer=replace(a.older, identity="explicit-reinstatement",
                                            effective=window("2024-08-01")),
                             older=a.newer, effective=window("2024-08-01"),
                             recorded_at=instant("2024-08-01T12:00:00Z"))
        self.assertEqual(replacement_at(reinstated, august, domains=DOMAINS), "fully_replaced")

    def test_cycle_uses_scope_time_cutoff_and_review(self):
        a = edge()
        reverse = replace(a, newer=a.older, older=a.newer)
        self.assertEqual(supplied_cycle([a, reverse], view(), domains=DOMAINS), "potentially_inconsistent")
        self.assertEqual(supplied_cycle([a, reverse], view(), domains=DOMAINS,
                                        compatible_interpretation=False), "inconsistent")
        self.assertEqual(supplied_cycle([a, reverse], view(), domains=DOMAINS,
                                        compatible_interpretation=True), "compatible_interpretation")
        self.assertEqual(supplied_cycle([a, replace(reverse, scope=ENTERPRISE)], view(),
                                        domains=DOMAINS), "separate_scopes")
        self.assertEqual(supplied_cycle([a, replace(reverse, scope=ENTERPRISE)], view()), "incomparable")
        self.assertEqual(supplied_cycle([a, replace(reverse, scope=None)], view(), domains=DOMAINS), "unresolved")
        self.assertEqual(supplied_cycle([a, replace(reverse, review="proposed")], view()), "unresolved")
        self.assertEqual(supplied_cycle([a, replace(reverse, effective=window("2024-06-01", "2024-07-15"))],
                                        view()), "separate_periods")
        late = replace(reverse, effective=window("2024-06-01", "2024-07-15"),
                       recorded_at=instant("2024-08-20T12:00:00Z"))
        self.assertEqual(supplied_cycle([a, late], view()), "unresolved")
        with self.assertRaises(ValueError):
            supplied_cycle([a, a], view())

    def test_prior_assumption_is_not_the_later_experiment(self):
        assumption = revision("D006", window("2024-01-31"), "2024-01-31T12:00:00Z",
                              entity_type="assumption")
        readout = revision("D015", window("2024-05-20"), "2024-05-20T12:00:00Z",
                            entity_type="outcome")
        earlier = view("2024-03-01", "2024-03-01")
        self.assertEqual(historical_eligibility(assumption, earlier), "eligible")
        self.assertEqual(historical_eligibility(readout, earlier), "ineligible")
        self.assertEqual(historical_eligibility(readout, view()), "eligible")
        self.assertEqual(interval_overlap(window("2024-04-01", "2024-05-01"),
                                          window("2024-07-16", "2024-07-30")), "no")

    def test_lifecycle_is_not_review_or_evidence(self):
        validate_lifecycle("decision", "rejected")
        validate_lifecycle("experiment", "completed")
        validate_lifecycle("assumption", "recorded")
        validate_lifecycle("product", None)
        for entity, state in [("experiment", "successful"), ("assumption", "supported"),
                              ("decision", "applicable"), ("product", "running")]:
            with self.subTest(entity=entity), self.assertRaises(ValueError):
                validate_lifecycle(entity, state)
        rejected = revision("alternative", window("2024-04-01"), "2024-04-01T12:00:00Z", review="rejected")
        self.assertEqual(historical_eligibility(rejected, view()), "eligible")
        self.assertEqual(historical_eligibility(rejected, replace(view(), accepted_only=True)), "ineligible")
