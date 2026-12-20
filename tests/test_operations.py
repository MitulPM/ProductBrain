from dataclasses import replace
import json
import unittest

from engine.python.operations import Authority, advertised, invoke, invoke_serialized, schema_examples


class RegistryTests(unittest.TestCase):
    def test_serialized_and_inprocess_gate_agree_without_claimed_authority(self):
        grant=Authority("ws","relay","host",frozenset({"context:read"}),20)
        req,result=schema_examples()
        calls=[]
        def fetch(auth,ref):
            calls.append((auth.product,ref))
            return result
        opts={"workspace":"ws","now":10,"fetch":fetch}
        self.assertEqual(invoke(req,grant,**opts),invoke_serialized(json.dumps(req).encode(),grant,**opts))
        self.assertEqual(calls,[("relay","evidence-1#text")]*2)
        for packet,g,code in (({**req,"version":2},grant,"invalid"),
                           ({**req,"args":{"reference":"evidence-1#text","approval":True}},grant,"invalid"),
                           ({**req,"id":"not an id"},grant,"invalid"),
                           (req,replace(grant,expires=10),"denied"),(req,replace(grant,workspace="other"),"denied"),
                           (req,replace(grant,rights=frozenset()),"denied")):
            one=invoke(packet,g,**opts)["error"]
            two=invoke_serialized(json.dumps(packet).encode(),g,**opts)["error"]
            self.assertEqual((one["code"],two["code"]),(code,code))
            self.assertFalse(one["retryable"] or two["retryable"])
        malformed=b'{"id":"first","id":"last"}'
        self.assertEqual(invoke_serialized(malformed,grant,**opts)["error"]["code"],"invalid")
        self.assertEqual(len(calls),2)
        self.assertEqual(advertised(compatible_only=True),{"context.read":1})

    def test_generated_example_stays_in_sync_and_local_grant_fixture_reloads(self):
        from pathlib import Path
        import subprocess, sys, tempfile
        from engine.python.operation_fixture import exercise
        root = Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable,str(root/"scripts/generate_operation_examples.py"),"--check"],check=True)
        with tempfile.TemporaryDirectory() as workspace:
            result = exercise(workspace)
            self.assertEqual(result.pop("state"),"operation_fixture")
            self.assertTrue(all(result.values()),result)
