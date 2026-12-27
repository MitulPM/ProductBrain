import json
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import protected_recipient_supervisor as sup
from scripts.b1_guest_suspend import protected_recipient_service as svc
from scripts.b1_guest_suspend import protected_recipient_isolation as iso


class SupervisorContract(unittest.TestCase):
    def test_only_exact_four_methods(self):
        for method in ("initialize","initialized","thread/start","mcpServer/tool/call"):
            row=json.loads(sup.packet(method,"thread_1"))
            self.assertEqual(row["method"],method)
            if method=="mcpServer/tool/call":
                self.assertEqual(row["params"]["arguments"],{"reference":sup.REF})
        with self.assertRaises(svc.Held):sup.packet("turn/start","thread_1")
        with self.assertRaises(svc.Held):sup.packet("mcpServer/tool/call","../foreign")
        self.assertEqual(json.loads(sup.packet("mcpServer/tool/call","thread_1","wrong_scope"))["params"]["arguments"],{"reference":sup.FOREIGN})

    def test_strict_protocol_no_requests_or_auth(self):
        raw=lambda row:json.dumps(row).encode()
        self.assertEqual(sup.response(raw({"jsonrpc":"2.0","id":1,"result":{"x":1}}),1),{"x":1})
        self.assertIsNone(sup.response(raw({"jsonrpc":"2.0","method":"thread/started"}),1))
        for row in ({"jsonrpc":"2.0","method":"account/login"},
                    {"jsonrpc":"2.0","id":1,"method":"thread/started"},
                    {"jsonrpc":"2.0","id":2,"result":{}},
                    {"jsonrpc":"2.0","id":1,"error":{}},
                    {"jsonrpc":"2.0","method":"unknown"}):
            with self.assertRaises(svc.Held):sup.response(raw(row),1)
        with self.assertRaises(svc.Held):sup.response(b'{"id":1,"id":2}',1)

    def test_exact_passage_and_denial_only(self):
        result={"content":[{"type":"text","text":sup.PASSAGE}],
                "structuredContent":{"reference":sup.REF,"quote":sup.PASSAGE}}
        self.assertTrue(sup.tool_result(result,"positive"))
        with self.assertRaises(svc.Held):sup.tool_result(result,"queued_revoke")
        result["structuredContent"]["extra"]="private"
        with self.assertRaises(svc.Held):sup.tool_result(result,"positive")

    def test_exact_unit_identity(self):
        raw=("MainPID=123\nActiveState=active\nControlGroup="+iso.CGROUP+"\nInvocationID="+"a"*32+"\n").encode()
        self.assertEqual(sup.service_projection(raw),(123,"a"*32))
        for changed in (raw.replace(b"active",b"inactive"),raw.replace(b"123",b"0"),raw.replace(iso.CGROUP.encode(),b"/foreign")):
            with self.assertRaises(svc.Held):sup.service_projection(changed)

    def test_disabled_before_any_guest_process(self):
        with patch.object(svc,"stock_guest_guard") as guard,patch.object(sup.subprocess,"Popen") as popen:
            with self.assertRaises(svc.Held):sup.run({},None,"positive")
            guard.assert_not_called();popen.assert_not_called()
