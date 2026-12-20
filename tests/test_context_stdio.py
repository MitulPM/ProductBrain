from io import BytesIO,StringIO
import json
import unittest

from engine.python.context_stdio import run
from engine.python.operations import MAX_BODY


class ContextStdioTests(unittest.TestCase):
    def test_one_json_reply_and_no_echo_on_invalid_or_denied(self):
        secret = "a"*64
        calls=[]
        def adapter(query,grant):
            calls.append((query,grant))
            return {"ok":False,"error":{"code":"denied","trace":"trace","retryable":False}}
        data = {"request":{"operation":"context.read","version":1,"id":"test","args":{"reference":"sample#text"}},
                "grant":secret}
        good = json.dumps(data).encode()
        for raw,expected in [(good,3),(good[:-1],2),(good+b"x"*MAX_BODY,2),
                             (b'{"grant":"fake","grant":"other","request":{}}',2)]:
            out,err=StringIO(),StringIO()
            status=run(BytesIO(raw),out,err,adapter)
            self.assertEqual(status,expected)
            self.assertIn("error",json.loads(out.getvalue()))
            self.assertEqual(len(out.getvalue().splitlines()),1)
            self.assertNotIn(secret,out.getvalue()+err.getvalue())
        self.assertEqual(calls,[(data["request"],secret)])

    def test_success_holds_diagnostics_empty(self):
        out,err=StringIO(),StringIO()
        result={"ok":True,"id":"read-one","result":{"reference":"r1#text","quote":"original"}}
        code=run(BytesIO(json.dumps({"request":{},"grant":"d"*64}).encode()),out,err,lambda *_:result)
        self.assertEqual(code,0)
        self.assertEqual(json.loads(out.getvalue()),result)
        self.assertEqual(err.getvalue(),"")

    def test_cli_lease_is_rechecked_and_ordinary_evidence_grant_cannot_authorize_cli(self):
        from base64 import b64encode
        from contextlib import closing
        from tempfile import TemporaryDirectory
        import sqlite3
        from engine.python.evidence_api import action as evidence
        from engine.python.grant_api import CLI_PRINCIPAL, LocalAuthority

        with TemporaryDirectory() as path, closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            now=10
            local=LocalAuthority(path,"owner1",db,now=lambda:now)
            added=evidence(path,"add_evidence",{"caption":"Rule.md","replaces":None,
                           "bytes":b64encode(b"Exact local line\r\n").decode()})
            ref=added["reference"]
            request={"id":"cli-1","operation":"context.read","version":1,"args":{"reference":ref}}
            regular=local.owner_action("issue_evidence_grant",{"principal":"other-host","reference":ref})
            special=local.owner_action("issue_evidence_grant",{"principal":CLI_PRINCIPAL,"reference":ref})
            self.assertEqual(local.cli_read({"request":request,"grant":regular["token"]})["error"]["code"],"denied")
            exact=local.cli_read({"request":request,"grant":special["token"]})
            self.assertEqual(exact["result"]["quote"],"Exact local line\r\n")
            self.assertEqual(local.agent_read({"principal":CLI_PRINCIPAL}),{"state":"unavailable"})
            now=special["expires"]
            self.assertEqual(local.cli_read({"request":request,"grant":special["token"]})["error"]["code"],"denied")
