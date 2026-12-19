from dataclasses import replace
import unittest

from engine.python.behavior_contract import Behavior, Situation, assess, feature_reports


GUEST = Behavior("relay", "comments", "guest-access", "v8", "comment", "thread", "guest",
                 "single", "pilot", ("new_invite", "accepted"), "guest_may_comment",
                 ("enterprise",), ("no_paid_seat", "no_edit"),
                 (("paid_editor", "retain_edit_rights"),), ("approval-v8",))
CASE = Situation("relay", "comments", "comment", "thread", "guest", "single",
                 ("pilot",), ("new_invite", "accepted"))


class BehaviorTests(unittest.TestCase):
    def test_guest_enterprise_and_paid_editor_resolve_independently(self):
        self.assertEqual(assess(GUEST, CASE)["forbidden"], ("no_paid_seat", "no_edit"))
        self.assertEqual(assess(GUEST, replace(CASE, cohorts=("pilot", "enterprise")))["reason"],
                         "excluded_policy_not_supplied")
        self.assertEqual(assess(GUEST, replace(CASE, actor="paid_editor", facts=None, cohorts=None))["outcome"],
                         "retain_edit_rights")
        self.assertEqual(assess(GUEST, replace(CASE, product="other")), {"state":"unavailable"})

    def test_explicit_all_is_not_unspecified_and_unknown_fields_never_mint_defaults(self):
        outside = replace(CASE, cohorts=())
        self.assertEqual(assess(replace(GUEST, cohort="all"), outside)["state"], "applies")
        self.assertEqual(assess(replace(GUEST, cohort=None), outside)["state"], "unknown")
        for field in ("actor", "extent", "facts", "cohorts"):
            with self.subTest(field=field):
                self.assertEqual(assess(GUEST, replace(CASE, **{field:None}))["state"], "unknown")
        self.assertEqual(assess(replace(GUEST, outcome=None), CASE)["state"], "unknown")

    def test_one_reminder_does_not_authorize_series_or_payment_changes(self):
        reminder = replace(GUEST, action="cancel", object="reminder", extent="next")
        action = replace(CASE, action="cancel", object="reminder", extent="next")
        self.assertEqual(assess(reminder, action)["state"], "applies")
        self.assertEqual(assess(reminder, replace(action, extent="series"))["reason"], "different_extent")
        self.assertEqual(assess(reminder, replace(action, object="subscription"))["reason"], "different_action")

    def test_conflicting_reports_stay_reachable_when_exception_is_scoped_or_evaluator_reverted(self):
        reports = (replace(GUEST, revision="v1", outcome="can_comment", evidence=("report-a",)),
                   replace(GUEST, revision="v2", outcome="cannot_comment", evidence=("report-b",)))
        view = feature_reports("relay", "comments", reports, GUEST, CASE)
        outside = feature_reports("relay", "comments", reports, GUEST, replace(CASE, cohorts=()))
        raw = feature_reports("relay", "comments", reports, GUEST, CASE, mode="raw")
        self.assertEqual(view["reports"], outside["reports"])
        self.assertEqual(view["reports"], raw["reports"])
        self.assertEqual([r["evidence"] for r in view["reports"]], [("report-a",),("report-b",)])
        self.assertEqual(view["exception"]["state"], "applies")
        self.assertEqual(outside["exception"]["state"], "inapplicable")
        self.assertEqual(raw["exception"]["state"], "not_evaluated")

    def test_marker_gated_fixture_preserves_exact_raw_rows_across_connections(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from engine.python.behavior_fixture import action
        with TemporaryDirectory() as sandbox:
            self.assertEqual(action(sandbox, "explicit"), {"state":"unavailable"})
            self.assertEqual(action(sandbox, "raw", enabled=True), {"state":"unavailable"})
            self.assertEqual(list(Path(sandbox).iterdir()), [])
            first = action(sandbox, "explicit", enabled=True)
            raw = action(sandbox, "raw", enabled=True)
            self.assertEqual(first["stored"], raw["stored"])
            self.assertEqual(first["reports"], raw["reports"])
            self.assertEqual(raw["exception"], "not_evaluated")
            self.assertTrue(all(first[k] for k in ("guest","enterprise","editor","unknown","all_vs_unspecified","next_only")))
