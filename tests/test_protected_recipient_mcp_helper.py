import json
import socket
import unittest
from scripts.b1_guest_suspend import protected_recipient_mcp_helper as helper


class HelperTest(unittest.TestCase):
    def test_exact_read_contract(self):
        row=json.loads(helper.request("kept#text"))
        self.assertEqual(row,{"operation":"read_evidence","product":"product","reference":"kept#text",
                              "fields":["bytes","reference"]})
        for ref in ("foreign", "../kept#text", "kept#text\n", None):
            self.assertIsNone(helper.request(ref))

    def test_reply_projection_no_caption_extra_or_wrong_ref(self):
        value={"state":"passage","passage":{"reference":"kept#text","bytes":"c2VsZWN0ZWQ="}}
        raw=json.dumps(value).encode()
        self.assertEqual(helper.response(raw,"kept#text"),{"reference":"kept#text","quote":"selected"})
        for passage in ({**value["passage"],"caption":"secret"},
                        {**value["passage"],"reference":"other#text"},
                        {**value["passage"],"bytes":"bad!"}):
            self.assertIsNone(helper.response(json.dumps({**value,"passage":passage}).encode(),"kept#text"))
        self.assertIsNone(helper.response(raw.replace(b'"state":',b'"state":"other","state":'),"kept#text"))
        self.assertIsNone(helper.response(raw,"other#text"))

    def test_actual_synthetic_seqpacket_roundtrip(self):
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            a.settimeout(1);b.settimeout(1)
            b.send(b'{"state":"passage","passage":{"reference":"kept#text","bytes":"c2VsZWN0ZWQ="}}')
            self.assertEqual(helper.read_from_connected(a,"kept#text"),{"reference":"kept#text","quote":"selected"})
            self.assertEqual(b.recv(4096),helper.request("kept#text"))


    def test_exact_shared_protocol_imports_without_owner_transport(self):
        import subprocess,sys,shutil,tempfile
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]/"engine/python"
        with tempfile.TemporaryDirectory() as work:
            for name in ("mcp_stdio.py","operations.py"):shutil.copyfile(root/name,Path(work)/name)
            result=subprocess.run([sys.executable,"-I","-c",
                "import sys;sys.path.insert(0,sys.argv[1]);import mcp_stdio;assert callable(mcp_stdio.serve);assert 'context_transport' not in sys.modules;assert 'workspace_service' not in sys.modules",work],
                capture_output=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr.decode())
        self.assertEqual(helper.main(),3)

    def test_bound_request_uses_immutable_reviewed_product_not_literal(self):
        from engine.python import protected_mcp_wire as wire
        binding=wire.Binding("a"*32,"b"*32);reference="c"*32+"#text"
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            a.settimeout(1);b.settimeout(1)
            b.send(json.dumps({"state":"passage","passage":{"reference":reference,"bytes":"c2VsZWN0ZWQ="}}).encode())
            self.assertEqual(helper.read_from_connected(a,reference,binding=binding),{"reference":reference,"quote":"selected"})
            self.assertEqual(json.loads(b.recv(4096)),{"operation":"read_evidence","product":"a"*32,"reference":reference,"fields":["bytes","reference"]})
            self.assertIsNone(helper.read_from_connected(a,"kept#text",binding=binding))
        from unittest.mock import patch
        with patch.object(helper.socket,"socket",side_effect=AssertionError("No socket")):
            self.assertIsNone(helper.connect_fixed(reference,None))
            self.assertIsNone(helper.connect_fixed(reference,{"product":"forged"}))
            self.assertIsNone(helper.connect_fixed("bad",binding))

    def test_fixed_main_remains_disabled_before_binding_read(self):
        from unittest.mock import patch
        with patch.object(helper.socket,"socket",side_effect=AssertionError("No socket")):
            self.assertEqual(helper.main(),3)
