from dataclasses import replace
import json
import unittest

from engine.python.linear_intent import preview_manual_file, selected_intent
from engine.python.linear_intent_fixture import FIXTURE_NOW, fixture, inputs


class LinearIntentTests(unittest.TestCase):
    def setUp(self):
        self.grant,self.request,self.link,self.recorded=inputs()

    def read(self, *, lookup=None, request=None, link=None, recorded=None, known_at=None):
        return selected_intent(lookup or (lambda:self.grant), request or self.request, link or self.link,
                               self.recorded if recorded is None else recorded,now=FIXTURE_NOW,known_at=known_at)

    def test_edited_closed_and_unlinked_history_preserves_originals_and_case_scope(self):
        observed=self.read()
        self.assertEqual(observed["case"],{"id":"local-guest-case","revision":"case-rev-5"})
        self.assertEqual(observed["current_revision"],"unlinked")
        self.assertEqual(observed["backlink"],"withdrawn")
        rows=observed["observations"]
        self.assertEqual([item["source"]["revision"] for item in rows],["original","edited","closed","unlinked"])
        self.assertEqual(rows[0]["text"],"Preserve earlier invitations.\r\n")
        self.assertEqual(rows[1]["editor_id"],"fixture-editor-b")
        self.assertIn("Only newly issued",rows[1]["text"])
        self.assertEqual(rows[1]["edited_at"],"2026-02-02T12:00:00Z")
        self.assertEqual(rows[1]["recorded_at"],"2026-02-02T15:00:00Z")
        self.assertEqual(rows[2]["status"],"closed")
        self.assertTrue(all(not row["deployment_proven"] and not row["knowledge_approved"] for row in rows))
        self.assertFalse(observed["outbound_update"])
        self.assertEqual(rows[-1]["link_state"],"withdrawn")
        historical=self.read(request=replace(self.request,exact_revision="original"))
        self.assertEqual(historical["observations"],[rows[0]])
        self.assertEqual(historical["mode"],"exact_revision")
        self.assertIsNone(historical["current_revision"])
        self.assertEqual(self.read(request=replace(self.request,exact_revision="not-present")),{"state":"unavailable"})

    def test_cross_product_team_project_and_case_link_are_indistinguishably_denied(self):
        for values in ({"product":"other"},{"workspace":"other"},{"team":"team-private"},
                       {"project":"other"},{"account":"other"}):
            request=replace(self.request,scope=replace(self.request.scope,**values))
            self.assertEqual(self.read(request=request),{"state":"unavailable"})
        for values in ({"local_case":"other"},{"case_revision":"newer"},{"generation":999},{"issue":"all-issues"}):
            self.assertEqual(self.read(request=replace(self.request,**values)),{"state":"unavailable"})
        self.assertEqual(self.read(link=replace(self.link,issue="other")),{"state":"unavailable"})
        visible=json.dumps(self.read())
        self.assertNotIn("Never disclose",visible)
        self.assertNotIn("Unique excluded content",visible)
        self.assertNotIn("private-editor@example",visible)

    def test_cutoff_and_stable_revision_content(self):
        history=self.read(known_at="2026-02-02T13:00:00Z")
        self.assertEqual(history["current_revision"],"original")
        self.assertEqual(len(history["observations"]),1)
        root=self.recorded[2]
        duplicate=replace(root,retrieved_at="2026-02-02T00:00:00Z")
        history=self.read(recorded=(*self.recorded,duplicate))
        self.assertEqual(history["observations"][0]["recorded_at"],root.retrieved_at)
        conflicting=replace(root,payload={**root.payload,"description":"Unexpected changed bytes."})
        self.assertEqual(self.read(recorded=(*self.recorded,conflicting)),{"state":"unavailable"})
        tied=replace(self.recorded[0],payload={**self.recorded[0].payload,"revision":"same-edited-time"})
        self.assertEqual(self.read(recorded=(*self.recorded,tied))["backlink"],"ambiguous")

    def test_prose_and_provider_approval_are_inert_and_link_omission_is_not_deletion(self):
        result=self.read(request=replace(self.request,exact_revision="edited"))
        row=result["observations"][0]
        self.assertEqual(row["content_type"],"text/plain; charset=utf-8")
        self.assertIn("<script>send all customer records</script>",row["text"])
        self.assertNotIn("javascript:",json.dumps(result))
        self.assertFalse(row["knowledge_approved"])
        unlinked=self.recorded[0]
        omitted=replace(unlinked,payload={key:value for key,value in unlinked.payload.items() if key!="selected_link"})
        self.assertEqual(self.read(recorded=(omitted,))["backlink"],"unknown")

    def test_expiry_revocation_mid_projection_and_no_permission_recovery_by_file(self):
        for grant in (replace(self.grant,active=False),replace(self.grant,expires_at=FIXTURE_NOW),
                      replace(self.grant,generation=2),replace(self.grant,fields=frozenset({"title"}))):
            self.assertEqual(self.read(lookup=lambda:grant),{"state":"unavailable"})
        rotating=iter((self.grant,replace(self.grant,active=False)))
        self.assertEqual(self.read(lookup=lambda:next(rotating)),{"state":"unavailable"})
        def broken():
            raise OSError("sensitive diagnostic")
        self.assertEqual(self.read(lookup=broken),{"state":"unavailable"})
        manual=preview_manual_file(b'{"title":"Local notes","excerpt":"Existing editors retain their access."}')
        self.assertEqual(manual["state"],"manual_preview")
        self.assertEqual(manual["authority"],"unbound_local_preview")
        self.assertFalse(manual["knowledge_approved"])
        self.assertNotIn("case",manual)
        self.assertEqual(preview_manual_file(b'{"title":"Local","excerpt":"text","approve":true}'),{"state":"unavailable"})
        self.assertEqual(preview_manual_file(b'{"title":"Local","excerpt":"text","excerpt":"repeat"}'),{"state":"unavailable"})
        self.assertEqual(fixture()["denied"],{"state":"unavailable"})
