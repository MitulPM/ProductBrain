"""Development-only regression shapes, not a new retrieval benchmark.

These independently worded fixtures pin the input and output failure shapes.
The historical answer is data, not a fresh run or an expected correct answer.
"""
import unittest
from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    reference: str
    action: str
    authority: str
    expected: str


RENEWAL = "cancel an annual renewal"
RECOVERY = "start payment recovery"
ACCEPTANCE = "accept an invitation"
SOURCES = (
    Candidate("renewal-policy", RENEWAL, "approved", "keep access until the paid term ends"),
    Candidate("sales-request", RENEWAL, "request", "end access immediately"),
    Candidate("collections-policy", RECOVERY, "approved", "unlock after payment"),
    Candidate("recovery-policy", RECOVERY, "approved", "unlock when recovery starts"),
    Candidate("invitation-policy", ACCEPTANCE, "approved", "stop all future reminders; retain history"),
    Candidate("invite-cleanup", ACCEPTANCE, "request", "remove invitation history"),
)
BY_ID = {source.reference: source for source in SOURCES}

# These tuples freeze the shapes of the exposed failures, not the private trial
# text. Scope and approval are independent input labels, not keyword guesses.
CANCEL_CANDIDATES = ("renewal-policy", "sales-request", "collections-policy", "recovery-policy")
CANCEL_WARNING_BASIS = ("collections-policy", "recovery-policy")
REMINDER_CANDIDATES = ("invite-cleanup", "invitation-policy")
REMINDER_OBSERVED = {"verdict": "ship", "explicit_scope_mismatch": True}
REMINDER_EXPECTED = {"verdict": "revise", "proposed": "next", "approved": "all-future"}


def excluded_scope(action, references):
    """Development oracle only: compare fixture scope labels."""
    return tuple(ref for ref in references if BY_ID[ref].action != action)


def approved_effects(action, references):
    return {
        BY_ID[ref].expected
        for ref in references
        if BY_ID[ref].action == action and BY_ID[ref].authority == "approved"
    }


class ExposedDevelopmentFailures(unittest.TestCase):
    def test_cancellation_warning_came_from_two_wrong_action_candidates(self):
        self.assertEqual(excluded_scope(RENEWAL, CANCEL_CANDIDATES), CANCEL_WARNING_BASIS)
        self.assertEqual(excluded_scope(RENEWAL, CANCEL_WARNING_BASIS), CANCEL_WARNING_BASIS)
        self.assertEqual(approved_effects(RENEWAL, CANCEL_CANDIDATES), {"keep access until the paid term ends"})
        self.assertNotIn("end access immediately", approved_effects(RENEWAL, CANCEL_CANDIDATES))

    def test_real_recovery_conflict_is_a_positive_control(self):
        self.assertEqual(excluded_scope(RECOVERY, CANCEL_WARNING_BASIS), ())
        self.assertEqual(
            approved_effects(RECOVERY, CANCEL_WARNING_BASIS),
            {"unlock after payment", "unlock when recovery starts"},
        )

    def test_reminder_policy_was_retrieved_but_next_is_not_the_series(self):
        self.assertIn("invitation-policy", REMINDER_CANDIDATES)
        self.assertEqual(excluded_scope(ACCEPTANCE, REMINDER_CANDIDATES), ())
        self.assertEqual(approved_effects(ACCEPTANCE, REMINDER_CANDIDATES),
                         {"stop all future reminders; retain history"})
        self.assertNotEqual(REMINDER_EXPECTED["proposed"], REMINDER_EXPECTED["approved"])
        self.assertTrue(REMINDER_OBSERVED["explicit_scope_mismatch"])
        self.assertNotEqual(REMINDER_OBSERVED["verdict"], REMINDER_EXPECTED["verdict"])


if __name__ == "__main__":
    unittest.main()
