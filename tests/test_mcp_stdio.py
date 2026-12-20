import json
from queue import Queue
from threading import Event, Thread
import tempfile
from pathlib import Path
import unittest

from engine.python.mcp_stdio import _grant, serve, TOOL, VERSION


class Duplex:
    def __init__(self):
        self.input = Queue()
        self.output = Queue()

    def readline(self, _):
        return self.input.get(timeout=4)

    def write(self, text):
        self.output.put(json.loads(text))

    def flush(self):
        pass

    def put(self, method, ident=None, **params):
        message={"jsonrpc":"2.0","method":method,"params":params}
        if ident is not None:
            message["id"]=ident
        self.input.put(json.dumps(message).encode()+b"\n")

    def get(self):
        return self.output.get(timeout=3)


class LocalMcpTests(unittest.TestCase):
    def test_discover_read_cancel_and_reject_owner_tool(self):
        connection=Duplex()
        started,release=Event(),Event()
        def read(ref):
            if ref=="slow#text":
                started.set()
                release.wait(3)
            return {"reference":ref,"quote":"Keep the editor's existing rights."}
        thread=Thread(target=serve,args=(connection,connection,read),daemon=True)
        thread.start()
        connection.put("tools/list",1)
        self.assertEqual(connection.get()["error"]["code"],-32002)
        connection.put("initialize",2,protocolVersion=VERSION,capabilities={},clientInfo={"name":"test","version":"1"})
        self.assertEqual(connection.get()["result"]["protocolVersion"],VERSION)
        connection.put("notifications/initialized")
        connection.put("tools/list",3)
        self.assertEqual(connection.get()["result"]["tools"],[TOOL])
        connection.put("tools/call",4,name="decision_confirm",arguments={"approval":True})
        self.assertEqual(connection.get()["error"]["code"],-32602)
        connection.put("tools/call",5,name=TOOL["name"],arguments={"reference":"rule#text"})
        self.assertEqual(connection.get()["result"]["structuredContent"]["reference"],"rule#text")
        connection.put("tools/call",6,name=TOOL["name"],arguments={"reference":"slow#text"})
        self.assertTrue(started.wait(3))
        connection.put("notifications/cancelled",requestId=6)
        connection.put("ping",7)
        self.assertEqual(connection.get()["id"],7)
        release.set()
        connection.put("ping",8)
        self.assertEqual(connection.get()["id"],8)
        connection.input.put(b"")
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(connection.output.empty())

    def test_lease_requires_regular_private_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"mcp-lease"
            path.write_text("a"*64+"\n")
            path.chmod(0o644)
            self.assertIsNone(_grant(path))
            path.chmod(0o600)
            self.assertEqual(_grant(path),"a"*64)
            alternate=path.with_name("alias")
            alternate.symlink_to(path)
            self.assertIsNone(_grant(alternate))
