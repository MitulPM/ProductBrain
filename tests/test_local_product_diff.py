from copy import deepcopy
import unittest

from engine.python.local_product_diff import compare_local_product_diff


class LocalProductDiffTest(unittest.TestCase):
    def setUp(self):
        p,d,c=("a"*32,"b"*32,"c"*32)
        self.accepted={"state":"accepted","receipt":"d"*32,"version":1,"selection":{
          "basis":{"product":p,"draft":d,"case_id":c,"draft_revision":1,"draft_receipt":"e"*32},
          "metadata":{"conditions":[{"condition":"New guests only"}],"outcome":"Can view",
          "protections":{"state":"recorded","items":["Paid editors keep editing"]},
          "exclusions":{"state":"recorded","items":["Enterprise"]},
          "questions":{"state":"recorded","items":["What about old guests?"]},
          "effective_from":"2026-01-01T00:00:00Z","effective_end":{"state":"open"}}}}
        self.proposal={"state":"saved_case","record":{"product":p,"draft":d,"revision":2,"receipt":"f"*32,
          "case":{"id":c,"name":"Guest access","condition":"New guests only","outcome":"Can comment"}}}

    def test_exact_condition_changes_outcome_not_protection(self):
        before=deepcopy((self.accepted,self.proposal))
        result=compare_local_product_diff(self.accepted,self.proposal)
        self.assertEqual(result["coverage"],"partial")
        self.assertEqual(result["outcomes"][0]["status"],"outcome_changed")
        self.assertEqual(result["protected"]["rows"][0]["status"],"fulfillment_unresolved")
        self.assertEqual(result["excluded"]["rows"][0]["status"],"not_evaluated")
        self.assertEqual(result["open_questions"]["rows"][0]["status"],"open")
        self.assertEqual((self.accepted,self.proposal),before)
        self.proposal["record"]["case"]["outcome"]="Can view"
        self.assertEqual(compare_local_product_diff(self.accepted,self.proposal)["outcomes"][0]["status"],"outcome_unchanged")

    def test_missing_expected_outcome_and_qualifier_do_not_infer_impact(self):
        case=self.proposal["record"]["case"]
        case["outcome"]=None
        self.assertEqual(compare_local_product_diff(self.accepted,self.proposal)["outcomes"][0]["reason"],
                         "proposal_outcome_not_recorded")
        case["outcome"]="Can comment"
        self.accepted["selection"]["metadata"]["conditions"][0]["plan"]="Pro"
        self.assertEqual(compare_local_product_diff(self.accepted,self.proposal)["outcomes"][0]["reason"],
                         "conditions_not_exactly_comparable")

    def test_foreign_record_or_unaccepted_basis_fails_closed(self):
        for key in ("product","draft"):
            foreign=deepcopy(self.proposal)
            foreign["record"][key]="0"*32
            self.assertEqual(compare_local_product_diff(self.accepted,foreign),{"state":"unavailable"})
        self.assertEqual(compare_local_product_diff({"state":"needs_review"},self.proposal),{"state":"unavailable"})

    def test_raw_revisions_never_substitute_approved_text_or_normalize_draft_words(self):
        legacy=compare_local_product_diff(self.accepted,self.proposal)
        self.assertNotIn("raw_revisions",legacy)
        basis=self.accepted["selection"]["basis"]
        basis["draft_case"]={"name":"Prior title","condition":"New guests only","outcome":"Earlier draft, not approved."}
        self.proposal["record"]["case"].update(name="Renamed draft",condition="New guests only  ",outcome=None)
        result=compare_local_product_diff(self.accepted,self.proposal)
        self.assertEqual(result["outcomes"][0]["status"],"unknown")
        self.assertEqual(result["outcomes"][0]["accepted"]["outcome"],"Can view")
        self.assertEqual(result["raw_revisions"],{
          "earlier":{"revision":1,"receipt":"e"*32,"case":basis["draft_case"]},
          "selected":{"revision":2,"receipt":"f"*32,"case":{
            "name":"Renamed draft","condition":"New guests only  ","outcome":None}}})
        basis["draft_receipt"]="not-a-receipt"
        self.assertNotIn("raw_revisions",compare_local_product_diff(self.accepted,self.proposal))
