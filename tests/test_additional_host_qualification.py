"""No host account, settings, installed executable, or fixture grant secrets."""
import importlib.util
import json
from pathlib import Path
from queue import Queue
from threading import Thread
import unittest

from engine.python.mcp_stdio import serve, VERSION, TOOL

spec = importlib.util.spec_from_file_location("probe_additional_hosts",
    Path(__file__).resolve().parents[1] / "scripts/probe_additional_hosts.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Wire:
    def __init__(self):
        self.inputs, self.outputs = Queue(), Queue()

    def readline(self, _limit):
        return self.inputs.get(timeout=4)

    def write(self, frame):
        self.outputs.put(json.loads(frame))

    def flush(self):
        pass

    def send(self, method, ident=None, **params):
        packet = {"jsonrpc":"2.0", "method":method, "params":params}
        if ident is not None:
            packet["id"] = ident
        self.inputs.put((json.dumps(packet) + "\n").encode())
        if ident is not None:
            output = self.outputs.get(timeout=3)
            assert output["id"] == ident
            return output


class HostQualification(unittest.TestCase):
    def test_an_executable_is_not_an_extension_skill_or_tool_read(self):
        matrix = {row["host"]:row for row in probe.inventory(
            lambda command: f"/fixture/{command}" if command in ("code","gemini") else None)}
        self.assertEqual(matrix["copilot"]["candidate"], "code")
        self.assertEqual(matrix["gemini-cli"]["availability"], "candidate-executable")
        self.assertEqual(matrix["generic-mcp"]["availability"], "no-specific-executable")
        self.assertEqual(matrix["cursor"]["availability"], "not-on-path")
        for row in matrix.values():
            self.assertIsNone(row["version"])
            self.assertEqual(row["skill_discovery"], "unverified")
            self.assertEqual(row["scoped_read"], "unverified")
            self.assertEqual(row["fallback"], "owner-reviewed-file")
            self.assertFalse(row["offer_host_launch"])

    def test_independent_stdio_fixture_denies_stale_read_and_forged_approval(self):
        # The local owner is represented by a test adapter; installed grant lifecycle
        # and the actual Codex entrance remain independently covered in Linux smoke.
        wire = Wire()
        exact = {"reference":"paid-editor#text","quote":"Existing paid editors retain edit rights.\r\n"}
        authority = {"active":True}
        def read(reference):
            return dict(exact) if authority["active"] and reference == exact["reference"] else None
        process = Thread(target=serve,args=(wire,wire,read),daemon=True)
        process.start()
        try:
            answer = wire.send("initialize",1,protocolVersion=VERSION,capabilities={},
                               clientInfo={"name":"generic-test-client","version":"1"})
            self.assertEqual(answer["result"]["protocolVersion"], VERSION)
            wire.send("notifications/initialized")
            self.assertEqual(wire.send("tools/list",2)["result"]["tools"], [TOOL])
            def invoke(ident, reference):
                return wire.send("tools/call",ident,name=TOOL["name"],arguments={"reference":reference})["result"]
            original = invoke(3,exact["reference"])
            self.assertEqual(original["structuredContent"], exact)
            authority["active"] = False
            denied = invoke(4,exact["reference"])
            self.assertTrue(denied["isError"])
            self.assertNotIn("structuredContent", denied)
            self.assertEqual(wire.send("tools/call",5,name="decision_confirm",
                                       arguments={"approval":True})["error"]["code"], -32602)
            self.assertEqual(exact["quote"], "Existing paid editors retain edit rights.\r\n")
            # Owner fixture explicitly reopens previous authority, never the host.
            authority["active"] = True
            self.assertTrue(invoke(6,"another-product#text")["isError"])
            self.assertEqual(invoke(7,exact["reference"]), original)
        finally:
            wire.inputs.put(b"")
            process.join(3)
        self.assertFalse(process.is_alive())
