import unittest
from unittest.mock import patch
from scripts.smoke_codex_fd_inheritance import allowed_notification,helper_read,METHODS


class FDCharacterizationTest(unittest.TestCase):
    def test_never_respond_to_auth_model_or_server_request(self):
        self.assertTrue(allowed_notification({"method":"thread/started"}))
        for packet in ({"id":1,"method":"thread/started"},{"method":"account/updated"},
                       {"method":"turn/started"},{"method":"item/tool/call"},
                       {"method":"mcpServer/oauthLogin/completed"}):
            self.assertFalse(allowed_notification(packet))
        self.assertNotIn("turn/start",METHODS)

    def test_wrong_reference_does_not_touch_fd(self):
        with patch("scripts.smoke_codex_fd_inheritance.os.dup") as duplicate:
            self.assertIsNone(helper_read(64,123,456,"foreign#text"))
            duplicate.assert_not_called()

    def test_direct_response_failure_categories_never_copy_vendor_data(self):
        import io,json,time
        from types import SimpleNamespace
        from scripts.smoke_codex_fd_inheritance import exchange,Held
        for packet,expected in [
            ({"id":4,"error":{"code":-32602,"message":"PRIVATE","data":{"secret":"PRIVATE"}}},"rpc_invalid_params"),
            ({"id":4,"error":{"code":999123,"message":"PRIVATE"}},"rpc_other_error"),
            ({"id":4,"error":{"code":"PRIVATE"}},"rpc_error_malformed"),
            ({"id":91,"result":{"secret":"PRIVATE"}},"response_id"),
            ({"id":4,"method":"PRIVATE"},"server_request_forbidden"),
            ({"method":"account/PRIVATE"},"notification_forbidden"),
            ({"id":4,"result":"PRIVATE"},"result_shape"),
        ]:
            with self.subTest(expected=expected):
                proc=SimpleNamespace(stdin=io.BytesIO(),stdout=io.BytesIO())
                with self.assertRaises(Held) as raised:
                    exchange(proc,"mcpServer/tool/call",{},4,[json.dumps(packet).encode()+b"\n"],time.monotonic()+1)
                self.assertEqual(raised.exception.args,(expected,))
                self.assertNotIn("PRIVATE",str(raised.exception))

    def test_broker_reports_only_failed_phase_not_socket_exception(self):
        from scripts.smoke_codex_fd_inheritance import broker
        from unittest.mock import Mock
        endpoint=Mock()
        endpoint.recvmsg.side_effect=TimeoutError("PRIVATE")
        report=[]
        broker(endpoint,(1,2,3),(1,2),(3,4),b"x"*16,report,[])
        self.assertEqual(report,["nonce_receive"])
