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
