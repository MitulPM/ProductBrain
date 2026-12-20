"""Independently drive the installed local MCP protocol from a clean client."""
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile

from smoke_linux_workspace import report as live_report


def _recv(proc):
    if not select.select([proc.stdout],[],[],10)[0]:
        raise AssertionError("No MCP response arrived.")
    line=proc.stdout.readline(65537)
    if not line or len(line)>65536:
        raise AssertionError("MCP did not return a valid bounded frame.")
    answer=json.loads(line)
    assert answer["jsonrpc"]=="2.0"
    return answer


def _send(proc, method, ident=None, params=None):
    message={"jsonrpc":"2.0","method":method}
    if ident is not None:
        message["id"]=ident
    if params is not None:
        message["params"]=params
    proc.stdin.write(json.dumps(message,separators=(",",":")).encode()+b"\n")
    proc.stdin.flush()


def run(binary, root):
    owner_file=root/"org.productbrain.desktop/workspace-v1/.productbrain.owner.json"
    with subprocess.Popen([binary,"--draft-smoke-mcp-hold"],stdout=subprocess.PIPE,bufsize=0) as owner:
        try:
            ready=live_report(owner,b"PRODUCTBRAIN_DRAFT ")
            if ready.get("state")!="mcp_ready" or not isinstance(ready.get("token"),str):
                raise AssertionError("The disposable MCP owner was not ready.")
            token=ready["token"]
            reference=ready["reference"]
            incarnation=json.loads(owner_file.read_text())["incarnation"]
            with tempfile.TemporaryDirectory(dir=root) as private:
                grant=Path(private)/"lease"
                with os.fdopen(os.open(grant, os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600),"w") as out:
                    out.write(token)
                env=dict(os.environ,PB_MCP_LEASE_FILE=str(grant))
                env.pop("DISPLAY",None)
                env.pop("WAYLAND_DISPLAY",None)
                with subprocess.Popen([binary,"mcp","serve"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE,bufsize=0,env=env) as proc:
                    try:
                        argv=Path(f"/proc/{proc.pid}/cmdline").read_bytes()
                        if token.encode() in argv:
                            raise AssertionError("Grant must remain outside argv.")
                        _send(proc,"initialize",1,{"protocolVersion":"2025-06-18","capabilities":{},
                                                   "clientInfo":{"name":"clean-client","version":"1"}})
                        init=_recv(proc)
                        assert init["id"]==1 and init["result"]["protocolVersion"]=="2025-06-18"
                        _send(proc,"notifications/initialized")
                        _send(proc,"tools/list",2)
                        listed=_recv(proc)
                        tool=listed["result"]["tools"]
                        assert listed["id"]==2 and [t["name"] for t in tool]==["productbrain_context_read"]
                        _send(proc,"tools/call",3,{"name":tool[0]["name"],"arguments":{"reference":reference}})
                        good=_recv(proc)
                        if (good.get("id")!=3 or good.get("result",{}).get("structuredContent")!={
                                "reference":reference,"quote":"Existing paid editors retain edit rights.\r\n"}):
                            raise AssertionError("Installed MCP did not return the exact authorized case passage.")
                        _send(proc,"tools/call",4,{"name":"decision_confirm","arguments":{"approval":True}})
                        assert _recv(proc)["error"]["code"]==-32602
                        _send(proc,"tools/call",5,{"name":tool[0]["name"],"arguments":{"reference":"other#text"}})
                        assert _recv(proc)["result"]["isError"] is True
                        _send(proc,"tools/call",6,{"name":tool[0]["name"],"arguments":{"reference":reference}})
                        _send(proc,"notifications/cancelled",params={"requestId":6})
                        _send(proc,"ping",7)
                        response=_recv(proc)
                        # A reply which won the race before the notification is
                        # legal; the deterministic cancellation test blocks read.
                        if response["id"]==6:
                            response=_recv(proc)
                        assert response["id"]==7 and response["result"]=={}
                        proc.stdin.close()
                        assert proc.wait(timeout=10)==0
                        if token.encode() in proc.stderr.read():
                            raise AssertionError("Grant was printed to diagnostics.")
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=5)
            assert owner.poll() is None and json.loads(owner_file.read_text())["incarnation"]==incarnation
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=5)
    print("Installed local MCP: clean stdio handshake and one exact read, owner tool and cross-reference rejected, cancel/ping handled, original writer retained.")
