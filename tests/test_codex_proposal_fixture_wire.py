from io import BytesIO, StringIO
import json
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_codex_proposal_worker import LIMIT, TOOL, serve


class CodexProposalFixtureWireTests(TestCase):
    def test_exact_typed_arguments_only_and_no_text_echo(self):
        payload={"assignment_id":"a"*32,"wording":"Private synthetic proposal"}
        def request(uid,method,params=None):
            return {"id":uid,"jsonrpc":"2.0","method":method,"params":params or {}}
        def call(uid, value):
            return request(uid,"tools/call",{"name":TOOL,"arguments":value})
        frames=[request(1,"initialize"),{"method":"notifications/initialized","jsonrpc":"2.0"},
                request(2,"tools/list"),call(3,{**payload,"approve":True}),
                call(4,{**payload,"wording":"\0"}),call(5,payload)]
        wire=BytesIO("".join(json.dumps(x)+"\n" for x in frames).encode())
        sink=StringIO()
        observed=[]
        serve(wire,sink,lambda item:observed.append(item) is None)
        responses={x["id"]:x for x in map(json.loads,sink.getvalue().splitlines())}
        self.assertEqual([t["name"] for t in responses[2]["result"]["tools"]],[TOOL])
        self.assertTrue(responses[3]["result"]["isError"])
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertEqual(responses[5]["result"]["structuredContent"],{"state":"staged"})
        self.assertEqual(observed,[payload])
        self.assertNotIn(payload["wording"],sink.getvalue())
        self.assertNotIn(payload["assignment_id"],sink.getvalue())
        for bad in (b"x"*LIMIT+b"\n",b'{"id":1,"id":2,"jsonrpc":"2.0","method":"initialize"}\n'):
            out=StringIO()
            serve(BytesIO(bad),out,self.fail)
            self.assertEqual(out.getvalue(),"")
