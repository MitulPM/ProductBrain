from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timezone
import json
from unittest import TestCase

from engine.python.approved_agent_context import ReadBinding,read_context


class ManagedBaselineReadTest(TestCase):
    def test_bound_active_receipt_and_citation_only(self):
        reference="1"*32+"#text"
        binding=ReadBinding("a"*32,"b"*32,"c"*32,2,reference,12)
        live={"state":"accepted","receipt":binding.receipt,"version":2,"selection":{
              "basis":{"product":binding.product,"case_id":binding.case_id,"pins":[{"reference":reference,
                       "start_line":2,"end_line":2,"digest":"private"}]},
              "metadata":{"conditions":[{"condition":"Next invite"}],"outcome":"Guest can comment",
                          "protections":{"state":"recorded","items":["Paid editors retain editing"]},
                          "exclusions":{"state":"recorded","items":["Earlier invites"]},
                          "questions":{"state":"unknown","items":[]}}}}
        calls=[]
        def owner(operation,query):
            calls.append((operation,query))
            return deepcopy(live)
        def read(witness=binding,ref=reference,clock=11):
            return read_context(owner,witness,ref,clock=lambda:clock,
                wall=lambda:datetime(2026,12,20,tzinfo=timezone.utc))
        original=read()
        scoped=json.loads(original["quote"])
        self.assertEqual(scoped["protections"],live["selection"]["metadata"]["protections"])
        self.assertEqual(scoped["citation"],{"reference":reference,"start_line":2,"end_line":2})
        self.assertNotIn("private",original["quote"])
        self.assertEqual(calls[0][0],"read_baseline")
        self.assertEqual(read(ref="3"*32+"#text"),{})
        self.assertEqual(read(clock=12),{})
        self.assertEqual(read(witness=replace(binding,version=1)),{})
        self.assertEqual(read(witness=replace(binding,case_id="d"*32)),{})
        live["state"]="needs_review"
        self.assertEqual(read(),{})
