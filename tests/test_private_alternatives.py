from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.behavior_contract import Behavior, Situation
from engine.python.private_alternatives import AcceptedBase, Alternatives, Change, ModelOption, SimulationCase
from engine.python.private_alternatives_fixture import action as fixture

SCOPE = ("local-workspace", "owner", "firline", "guest-comments")
RULE = Behavior("firline", "guest-comments", "invite-policy", "approved-1",
                "open-invite", "comments", "guest", "single", "all", (), "View only", (),
                ("add-paid-seat",), (("paid-editor", "Keep editing access"),), ("policy-r1#line2",))
GUEST = Situation("firline", "guest-comments", "open-invite", "comments", "guest", "single", ("guest",), ())
CASES = (
    SimulationCase("new-guest", GUEST),
    SimulationCase("enterprise", replace(GUEST, cohorts=("guest", "enterprise"))),
    SimulationCase("offline", replace(GUEST, cohorts=None)),
    SimulationCase("series", replace(GUEST, extent="series")),
    SimulationCase("paid-editor", replace(GUEST, actor="paid-editor", cohorts=("paying",)), True),
)
COMMENT = Change("Comment trial", "guest", "Can comment", ("enterprise",), "single", expires_at=200)
VIEW = Change("View only", "guest", "View only", ("enterprise",), "single", expires_at=200)
OPTIONS = (ModelOption("View only", ()), ModelOption("Can comment", ("comment",)),
           ModelOption("Comment and take a seat", ("comment", "add-paid-seat")))


class AlternativesTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.decision = self.root / "immutable-decision"
        self.receipts = self.root / "immutable-receipts"
        self.decision.write_bytes(b'{"decision":"original","scope":"single"}\n')
        self.receipts.write_bytes(b'confirmed-original\x00')
        self.owner = object()
        self.rule = RULE
        self.db = sqlite3.connect(self.root / "what-if.sqlite")
        self.addCleanup(self.db.close)
        self.model = Alternatives(self.db, SCOPE, self.owner, self.base)

    def base(self, scope):
        self.assertEqual(scope, SCOPE)
        return AcceptedBase(*SCOPE[:2], self.rule, CASES, self.decision.read_bytes(), self.receipts.read_bytes(), OPTIONS)

    def fork(self, change=COMMENT):
        result = self.model.fork(self.owner, self.base(SCOPE).digest, change)
        self.assertEqual(result["state"], "private_variant")
        return result["variant"]

    def test_scope_exclusion_expiry_action_extent_and_protected_editor(self):
        variant = self.fork()
        result = self.model.simulate(self.owner, variant, at=199)
        by_id = {row["id"]:row for row in result["cases"]}
        self.assertEqual(result["state"], "simulated")
        self.assertEqual(result["controls"], ["paid-editor"])
        self.assertEqual(by_id["new-guest"]["baseline"], "View only")
        self.assertEqual(by_id["new-guest"]["outcome"], "Can comment")
        self.assertEqual(by_id["enterprise"]["reason"], "excluded")
        self.assertEqual(by_id["enterprise"]["outcome"], "View only")
        self.assertEqual(by_id["offline"]["state"], "unknown")
        self.assertIsNone(by_id["offline"]["outcome"])
        self.assertEqual(by_id["series"]["state"], "not_applicable")
        self.assertEqual(by_id["paid-editor"]["outcome"], "Keep editing access")
        self.assertEqual(by_id["paid-editor"]["protected_effects"], ["add-paid-seat"])
        after = {row["id"]:row for row in self.model.simulate(self.owner, variant, at=200)["cases"]}
        self.assertEqual(after["new-guest"]["reason"], "expired")
        self.assertEqual(after["new-guest"]["outcome"], "View only")

    def test_compare_and_return_only_eligible_selected_edits_as_preview(self):
        a, b = self.fork(), self.fork(VIEW)
        self.assertNotEqual(a, b)
        value = self.model.compare(self.owner, a, b, at=120)
        self.assertEqual(value["differing"], ["new-guest"])
        preview = self.model.preview(self.owner, a, at=120, selected=("new-guest",))
        self.assertEqual(preview["state"], "draft_preview")
        self.assertEqual(preview["authority"], "preview_only")
        self.assertNotIn("receipt", preview)
        self.assertEqual(preview["selected"], ["new-guest"])
        for case in ("paid-editor", "enterprise", "offline", "series", "missing"):
            self.assertEqual(self.model.preview(self.owner,a,at=120,selected=(case,)), {"state":"unavailable"})
        self.assertEqual(self.model.preview(self.owner,a,at=200,selected=("new-guest",)), {"state":"unavailable"})

    def test_discard_requires_export_and_preserves_b_original_bytes_and_receipts_after_restart(self):
        a, b = self.fork(), self.fork(VIEW)
        before = (self.decision.read_bytes(), self.receipts.read_bytes(), self.base(SCOPE).digest)
        self.assertEqual(self.model.discard(self.owner, a, offered="never-exported"), {"state":"unavailable"})
        copy = self.model.export(self.owner, a)
        self.assertEqual(copy["state"], "portable_variant")
        self.assertIn(a, copy["copy"])
        self.assertNotIn("confirmed-original", copy["copy"])
        self.assertEqual(self.model.discard(self.owner, a, offered=copy["discard_token"])["state"], "discarded")
        db = sqlite3.connect(self.root/"what-if.sqlite")
        self.addCleanup(db.close)
        resumed = Alternatives(db, SCOPE, self.owner, self.base)
        self.assertEqual(resumed.simulate(self.owner, a, at=120), {"state":"unavailable"})
        self.assertEqual(resumed.simulate(self.owner, b, at=120)["state"], "simulated")
        self.assertEqual(before, (self.decision.read_bytes(), self.receipts.read_bytes(), self.base(SCOPE).digest))

    def test_competing_parent_and_receipt_edits_require_rebase_and_preserve_old_export(self):
        old = self.fork()
        first_copy = self.model.export(self.owner, old)
        self.receipts.write_bytes(b"another-receipt")
        self.assertEqual(self.model.simulate(self.owner, old, at=120), {"state":"rebase_required"})
        self.assertEqual(self.model.preview(self.owner, old, at=120,selected=("new-guest",)), {"state":"rebase_required"})
        self.rule = replace(RULE, revision="approved-2")
        current = self.model.rebase(self.owner, old, expected_digest=self.base(SCOPE).digest, change=COMMENT)
        self.assertEqual(current["base_revision"], "approved-2")
        self.assertNotEqual(current["variant"], old)
        self.assertEqual(self.model.export(self.owner, old), first_copy)

    def test_real_fixture_boundary_reopened_db_preserves_exact_source_bytes(self):
        self.assertEqual(fixture(self.root, {"action":"reopen"}), {"state":"unavailable"})
        self.assertEqual(fixture(self.root, {"action":"start","unexpected":1}), {"state":"unavailable"})
        first = fixture(self.root, {"action":"start"})
        self.assertEqual(first["state"], "what_if_fixture")
        self.assertEqual(first["comparison"]["differing"], ["new-guest"])
        self.assertEqual(fixture(self.root, {"action":"expire"})["comparison"]["differing"], [])
        self.assertEqual(fixture(self.root, {"action":"preview"})["authority"], "preview_only")
        self.assertEqual(fixture(self.root, {"action":"discard","offered":"not-offered"}), {"state":"unavailable"})
        offered = fixture(self.root, {"action":"export"})["discard_token"]
        self.assertEqual(fixture(self.root, {"action":"discard","offered":offered})["state"], "what_if_discarded")
        self.assertEqual(fixture(self.root, {"action":"reopen"}), {
            "state":"what_if_reopened", "a_absent":True, "b_survived":True,
            "decision_unchanged":True, "receipts_unchanged":True, "evidence_unchanged":True,
        })
        db = sqlite3.connect(self.root/"private-alternatives-fixture-v1.sqlite3")
        self.addCleanup(db.close)
        with db:
            db.execute("UPDATE what_if_original SET receipt=?", (b"tampered",))
        self.assertEqual(fixture(self.root, {"action":"reopen"}), {"state":"unavailable"})
        self.assertFalse((self.root/"drafts-v1.sqlite3").exists())

    def test_disallowed_extent_scope_harmful_effect_and_unknown_outcomes_cannot_fork(self):
        digest = self.base(SCOPE).digest
        for edit in (replace(COMMENT, extent="series"), replace(COMMENT, cohort="staff"),
                     replace(COMMENT, outcome="Comment and take a seat"),
                     replace(COMMENT, outcome="Raw unsupported prediction")):
            self.assertEqual(self.model.fork(self.owner, digest, edit), {"state":"unavailable"})
        ident = self.fork()
        self.assertEqual(self.model.simulate(object(), ident, at=120), {"state":"unavailable"})
        alien = Alternatives(self.db, (*SCOPE[:3], "unrelated"), self.owner, lambda _scope: self.base(SCOPE))
        self.assertEqual(alien.simulate(self.owner, ident, at=120), {"state":"unavailable"})
        self.assertEqual(alien.export(self.owner, ident), {"state":"unavailable"})
        revoked = Alternatives(self.db, SCOPE, self.owner, lambda _scope: None)
        self.assertEqual(revoked.export(self.owner, ident), {"state":"unavailable"})
        self.assertEqual(revoked.discard(self.owner, ident, offered="not-authorized"),
                         {"state":"unavailable"})


if __name__ == "__main__":
    unittest.main()
