"""Disposable product diff cases; no real source facts, accounts or approvals."""
from dataclasses import FrozenInstanceError, replace
import unittest

from engine.python.product_diff import Case, Control, EvidenceRef, Snapshot, compare
from engine.python.product_diff_fixture import exact_evidence, golden_diff

POLICY = EvidenceRef("policy-base#text", 2, 4)
PROPOSAL = EvidenceRef("proposal-guest#text", 3, 4)
BILLING = EvidenceRef("billing-policy#text", 18, 19)
EDITOR = Case("paid-editor", "Paid editor", "paying", (), "Edit document", "Keep editing access", (), (POLICY,))
ADMIN = Case("admin", "Workspace administrator", "admin", (), "Manage access", "Keep admin access", (), (POLICY,))
GUEST = Case("new-guest", "New guest", "new-guest", ("Invited after launch",), "Open invitation",
             "Read without commenting", ("add-paid-seat",), (POLICY,))
EARLY = replace(GUEST, id="earlier-invite", label="Earlier invitation", cohort="existing-guests",
                conditions=("Invited before launch",))
BASE = Snapshot("firline", "guest-comments", "base-r1", "invitation-scope", True, (GUEST, EARLY, EDITOR, ADMIN))
PROPOSED = replace(BASE, revision="proposal-r2", cases=(
    replace(GUEST, outcome="Comment without taking an editor seat", evidence=(PROPOSAL,)),
    replace(EARLY, outcome=None, evidence=(PROPOSAL,)),
    ADMIN, EDITOR,
))
CONTROLS = (
    Control("no-new-seat", "Guest commenting must not add a paid seat", (GUEST.id, EARLY.id),
            "firline", "guest-comments", forbidden_effect="add-paid-seat", evidence=(BILLING,)),
    Control("edit-protection", "Paid editors keep editing access", (EDITOR.id,), "firline", "guest-comments",
            required_outcome=EDITOR.outcome, evidence=(POLICY,)),
)


class ProductDiffTests(unittest.TestCase):
    def test_golden_join_controls_and_unresolved_older_invite(self):
        view = compare(BASE, PROPOSED, CONTROLS)
        self.assertEqual(view["authority"], "comparison_only")
        self.assertNotIn("ready", view)
        rows = {row["id"]: row for row in view["rows"]}
        self.assertEqual({ident: row["classification"] for ident, row in rows.items()},
                         {"new-guest":"changed", "earlier-invite":"unknown",
                          "paid-editor":"unchanged", "admin":"unchanged"})
        self.assertEqual(rows[GUEST.id]["changed_fields"], ["outcome"])
        self.assertEqual(rows[GUEST.id]["before"]["evidence"][0]["reference"], POLICY.reference)
        self.assertEqual(rows[GUEST.id]["after"]["evidence"][0]["start_line"], 3)
        self.assertEqual(rows[EARLY.id]["reason"], "outcome_not_recorded")
        controls = {control["id"]: control for control in view["controls"]}
        self.assertEqual(controls["edit-protection"]["state"], "preserved")
        self.assertEqual(controls["no-new-seat"]["state"], "unresolved")
        self.assertEqual(controls["no-new-seat"]["forbidden_effect"], "add-paid-seat")
        self.assertEqual(controls["no-new-seat"]["evidence"][0]["reference"], BILLING.reference)
        self.assertIn({"id":"no-new-seat", "kind":"control", "reason":"control_unresolved"}, view["blockers"])

    def test_ordering_changes_nothing_rename_counts_only_as_wording(self):
        relabeled = replace(ADMIN, label="Admin")
        changed_order = replace(BASE, revision="same-behavior", cases=(relabeled, EDITOR, EARLY, GUEST))
        rows = {row["id"]: row for row in compare(BASE, changed_order)["rows"]}
        self.assertEqual(rows[ADMIN.id]["classification"], "wording_only")
        self.assertEqual(rows[ADMIN.id]["changed_fields"], [])
        self.assertTrue(all(row["classification"] == "unchanged" for ident,row in rows.items() if ident != ADMIN.id))

    def test_new_removed_and_incomplete_are_distinct(self):
        invite = replace(GUEST, id="enterprise-invite", cohort="enterprise")
        proposed = replace(PROPOSED, cases=(invite, EDITOR, ADMIN))
        result = compare(BASE, proposed)
        classes = {row["id"]:row["classification"] for row in result["rows"]}
        self.assertEqual(classes[invite.id], "added")
        self.assertEqual(classes[GUEST.id], "removed")
        partial = compare(BASE, replace(proposed, complete=False))
        classes = {row["id"]:row["classification"] for row in partial["rows"]}
        self.assertEqual(classes[GUEST.id], "unknown")

    def test_mismatched_scope_or_unknown_cohort_cannot_become_universal(self):
        unrelated = replace(PROPOSED, product="other")
        self.assertEqual(compare(BASE, unrelated, CONTROLS), {"state":"unavailable"})
        wrong_pop = replace(PROPOSED, scope="outside")
        self.assertEqual(compare(BASE, wrong_pop)["state"], "incomparable")
        unknown_pop = replace(PROPOSED, scope=None)
        self.assertEqual({row["classification"] for row in compare(BASE, unknown_pop)["rows"]}, {"unknown"})
        unresolved = replace(GUEST, cohort=None)
        view = compare(BASE, replace(PROPOSED, cases=(unresolved, EARLY, EDITOR, ADMIN)))
        row = next(row for row in view["rows"] if row["id"] == unresolved.id)
        self.assertIsNone(row["after"]["cohort"])
        self.assertEqual(row["classification"], "unknown")

    def test_control_violation_and_missing_dependency_are_not_labeled_ready(self):
        guest = replace(GUEST, forbidden_effects=(), dependencies=("check-billing",))
        view = compare(BASE, replace(PROPOSED, cases=(guest, EARLY, ADMIN, EDITOR)), CONTROLS)
        self.assertIn({"id":guest.id, "kind":"case", "reason":"dependency_not_in_proposal"}, view["blockers"])
        no_seat = next(control for control in view["controls"] if control["id"] == "no-new-seat")
        self.assertEqual(no_seat["state"], "violated")
        self.assertEqual(compare(BASE, PROPOSED, (replace(CONTROLS[0], product="elsewhere"),)), {"state":"unavailable"})

    def test_engine_fixture_resolves_the_original_no_seat_requirement(self):
        view = golden_diff()
        self.assertTrue(view["fixture"])
        self.assertEqual(len(view["rows"]), 4)
        control = next(row for row in view["controls"] if row["id"] == "no-seat")
        self.assertEqual(control["state"], "preserved")
        self.assertEqual(exact_evidence(**control["evidence"][0]), {
            "state": "fixture_evidence", "reference": "fixture-billing-control#text",
            "start_line": 2, "end_line": 2, "text": "Guest commenting must not add a paid seat.\n",
        })
        self.assertEqual(exact_evidence("fixture-billing-control#text", 4, 4), {"state": "unavailable"})

    def test_raw_fallback_is_immutable_deterministic_and_has_no_semantic_summary(self):
        raw = compare(BASE, PROPOSED, CONTROLS, mode="raw")
        self.assertFalse(raw["semantic_available"])
        self.assertEqual(raw["state"], "raw")
        self.assertNotIn("controls", raw)
        self.assertTrue(all("classification" not in row for row in raw["rows"]))
        self.assertEqual(raw, compare(replace(BASE,cases=tuple(reversed(BASE.cases))), PROPOSED, mode="raw"))
        with self.assertRaises(FrozenInstanceError):
            BASE.revision = "overwritten"
        with self.assertRaises(ValueError):
            replace(BASE, cases=(GUEST, GUEST))
        with self.assertRaises(ValueError):
            EvidenceRef("https://example.invalid/path", 1, 1)


if __name__ == "__main__":
    unittest.main()
