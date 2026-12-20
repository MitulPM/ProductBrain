"""Synthetic unit coverage for the installed replay's same-receipt assertion."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_codex_same_approval import verify_projection


class SameApprovalProjection(unittest.TestCase):
    def test_exact_decision_and_citation_only(self):
        reference="a"*32+"#text"
        scope={"product":"b"*32,"case_id":"c"*32}
        pin={"reference":reference,"start_line":4,"end_line":7,"digest":"d"*64}
        facts={"conditions":[{"condition":"Invited earlier"}],"outcome":"Keep access",
               "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
               "questions":{"state":"unknown","items":[]}}
        receipt={"receipt":"e"*32,"version":1}
        approval={**receipt,"selection":{"metadata":facts}}
        packet={"schema":"productbrain-managed-baseline-v1","case":scope["case_id"],"decision":receipt,
                **facts,"citation":{key:pin[key] for key in ("reference","start_line","end_line")},
                "scope_limits":"This is the selected approved case, not an evaluation of other customers."}
        def check(value):
            return verify_projection({"structuredContent":{"reference":reference,"quote":json.dumps(value)}},
                                     scope=scope,approval=approval,pin=pin)
        self.assertIsNone(check(packet))
        for altered in (
            {**packet,"decision":{**receipt,"receipt":"f"*32}},
            {**packet,"citation":{**packet["citation"],"start_line":5}},
            {**packet,"citation":pin},
            {**packet,"source_bytes":"Do not disclose"},
        ):
            with self.assertRaises(RuntimeError):
                check(altered)
