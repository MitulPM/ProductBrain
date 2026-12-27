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


    def test_fixed_helper_failure_and_genuine_local_socket_success(self):
        import os,socket,threading
        from scripts.smoke_codex_fd_inheritance import REF,PASSAGE,proc
        phases=[]
        self.assertIsNone(helper_read(-1,os.getpid(),proc(os.getpid())[1],REF,phases.append))
        self.assertEqual(phases,["fd_dup"])
        phases.clear()
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        result=[]
        with parent,child:
            parent.settimeout(3)
            thread=threading.Thread(target=lambda:result.append(helper_read(child.fileno(),os.getpid(),proc(os.getpid())[1],REF,phases.append)))
            thread.start()
            parent.sendall(b"x"*16)
            self.assertEqual(parent.recv(18),b"x"*16+b"R")
            parent.sendall(PASSAGE)
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(phases,[])
        self.assertEqual(result,[{"reference":REF,"quote":PASSAGE.decode("ascii")}])

    def test_helper_projection_and_result_classifier_are_literal_and_exact(self):
        import io,json
        from scripts.smoke_codex_fd_inheritance import DiagnosticSink,classify_tool_result,GENERIC_ERROR,HELPER_PREFIX,REF,PASSAGE
        packet={"jsonrpc":"2.0","id":9,"result":GENERIC_ERROR}
        for stage,expected in (("fd_dup","helper_fd_dup"),("PRIVATE","tool_error"),(None,"tool_error")):
            stream=io.StringIO();sink=DiagnosticSink(stream,lambda:stage)
            sink.write(json.dumps(packet)+"\n");sink.flush()
            row=json.loads(stream.getvalue())
            self.assertEqual(row["id"],9)
            self.assertIs(row["result"]["isError"],True)
            self.assertEqual(classify_tool_result(row["result"]),expected)
            self.assertNotIn("PRIVATE",stream.getvalue())
        for result in ({"isError":True,"content":[{"type":"text","text":HELPER_PREFIX+"fd_dup PRIVATE"}]},
                       {"isError":True,"content":[{"type":"text","text":HELPER_PREFIX+"fd_dup"}, {"type":"text","text":"extra"}]}):
            self.assertEqual(classify_tool_result(result),"tool_error")
        exact={"structuredContent":{"reference":REF,"quote":PASSAGE.decode("ascii")}}
        self.assertIsNone(classify_tool_result(exact))
        self.assertEqual(classify_tool_result({"structuredContent":{"reference":REF,"quote":"PRIVATE"}}),"tool_result_mismatch")
        # A positive-looking result doesn't bypass strict broker observation.
        from pathlib import Path
        source=(Path(__file__).resolve().parents[1]/"scripts/smoke_codex_fd_inheritance.py").read_text()
        self.assertLess(source.index("reason=classify_tool_result(result)"),source.index("worker.join(3)"))
        self.assertLess(source.index("worker.join(3)"),source.index('if report!=["observed"]'))


    def test_cleanup_held_does_not_promote_prior_observation_or_raw_reason(self):
        from scripts.smoke_codex_fd_inheritance import CleanupHeld
        observed={"state":"synthetic-inherited-channel-observed","phase":"direct_tool_return","reason":"PRIVATE"}
        projected=CleanupHeld("host_term_timeout",observed).safe_result
        self.assertEqual(projected,{"state":"fd-inheritance-held","phase":"cleanup","reason":"cleanup_unverified",
                                    "cleanup_stage":"host_term_timeout","prior_phase":"direct_tool_return"})
        held={"state":"fd-inheritance-held","phase":"direct_tool","reason":"helper_fd_dup","broker_stage":"pending"}
        self.assertEqual(CleanupHeld("worker_join",held).safe_result["prior_reason"],"helper_fd_dup")
        self.assertNotIn("prior_reason",CleanupHeld("PRIVATE",{**held,"reason":"PRIVATE"}).safe_result)
        self.assertNotIn("PRIVATE",str(CleanupHeld([],held).safe_result))
