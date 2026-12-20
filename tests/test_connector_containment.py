from dataclasses import FrozenInstanceError, replace
import unittest

from engine.python.connector_containment import ContainmentFixture, FLOWS, settings_projection
from engine.python.connector_containment_replay import replay, sample


class ContainmentTests(unittest.TestCase):
    def test_fixture_capture_contract_and_all_recovery_checks(self):
        outcome = replay()
        self.assertEqual(outcome.pop("state"), "connector_containment_replay")
        self.assertEqual(len(outcome), 10)
        self.assertTrue(all(flag is True for flag in outcome.values()), outcome)

    def test_manifest_is_immutable_and_never_confuses_templates_with_live_behavior(self):
        self.assertEqual(set(FLOWS), {"selected-files","github","posthog","linear","notion"})
        self.assertIsNone(settings_projection("unknown"))
        self.assertIsNone(settings_projection("selected-files")["fixture_destination"])
        with self.assertRaises(TypeError):
            FLOWS["another"] = FLOWS["github"]
        with self.assertRaises(FrozenInstanceError):
            FLOWS["github"].synthetic_destination = "https://elsewhere.invalid"
        for adapter in FLOWS:
            row = settings_projection(adapter)
            self.assertFalse(row["connected_by_default"])
            self.assertFalse(row["live_qualified"])
            self.assertIn("no credentials",row["fixture_credential_owner"])
            self.assertIn("No live provider" if adapter=="selected-files" else "unverified",row["live_boundary_unverified"])
            self.assertTrue(row["deletion"])

    def test_only_exact_destination_no_empty_or_foreign_authority_and_no_cred_field(self):
        harness = ContainmentFixture()
        binding,grant,envelope,_ = sample("notion")
        harness.enable_fixture_mode()
        self.assertFalse(harness.install_fixture_grant(replace(grant,permitted_request_fields=frozenset({"token"})),90))
        self.assertTrue(harness.install_fixture_grant(grant,90))
        for candidate in (
            replace(envelope,destination="https://notion.fixture.invalid:443"),
            replace(envelope,destination="https://notion.fixture.invalid/redirect"),
            replace(envelope,fields=("block_id","token")),replace(envelope,fields=()),
            replace(envelope,operation="publish"),
        ):
            self.assertIsNone(harness.begin(grant,candidate,100))
        self.assertIsNone(harness.begin(replace(grant,binding=replace(binding,workspace="other")),envelope,100))
        self.assertIsNone(harness.begin(grant,envelope,150))
        self.assertEqual(harness.captures,())

    def test_rotated_grant_cant_reuse_old_ticket_and_mismatched_reply_has_no_data(self):
        harness=ContainmentFixture()
        binding,grant,envelope,values=sample("posthog")
        harness.enable_fixture_mode()
        self.assertTrue(harness.install_fixture_grant(grant,100))
        first=harness.begin(grant,envelope,100)
        second=replace(grant,generation=2)
        self.assertTrue(harness.install_fixture_grant(second,101))
        self.assertEqual(harness.finish(first,binding,values,99,101),"quarantined")
        fresh=harness.begin(second,envelope,102)
        self.assertEqual(harness.finish(fresh,replace(binding,source="other"),values,101,102),"quarantined")
        self.assertEqual(harness.retained(binding,owner_may_inspect=True),())
        self.assertFalse(harness.delete_retained(binding,separately_confirmed=True))
        harness.disconnect_all()
        harness.enable_fixture_mode()
        self.assertFalse(harness.install_fixture_grant(second,103))
        self.assertIsNone(harness.begin(second,envelope,103))
