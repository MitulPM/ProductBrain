"""Bounded local MCP stdio, exposing only the versioned exact read registry."""
import json
import os
from pathlib import Path
import re
import stat
import sys
from threading import Event, Lock, Thread

if __package__:
    from .operations import _constant, _pairs
else:
    from operations import _constant, _pairs

VERSION = "2025-06-18"
LIMIT = 64 * 1024
TOKEN = re.compile(rb"[a-f0-9]{64}\Z")
REFERENCE = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
TOOL = {
    "name":"productbrain_context_read",
    "description":"Read one exact, owner-authorized ProductBrain evidence passage.",
    "inputSchema":{"type":"object","properties":{"reference":{"type":"string","maxLength":133}},
                   "required":["reference"],"additionalProperties":False},
    "annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False},
}


def _id(value):
    return (type(value) is int and -(2**53)+1 <= value <= 2**53-1
            or isinstance(value,str) and 1 <= len(value) <= 100)


def serve(source, sink, read):
    """Process one client, never start an owner, and suppress cancelled replies."""
    lock = Lock()
    pending = {}
    ready = negotiated = False

    def send(request_id, *, result=None, code=None, message="Invalid request"):
        packet = {"jsonrpc":"2.0","id":request_id}
        if code is None:
            packet["result"] = result
        else:
            packet["error"] = {"code":code,"message":message}
        raw = json.dumps(packet,ensure_ascii=True,separators=(",",":"))
        if len(raw)+1 > LIMIT:
            raw = json.dumps({"jsonrpc":"2.0","id":request_id,
                              "error":{"code":-32603,"message":"Result exceeds the local limit."}},
                             ensure_ascii=True,separators=(",",":"))
        sink.write(raw+"\n")
        sink.flush()

    def start(request_id, reference):
        cancel = Event()
        def worker():
            try:
                result = None if cancel.is_set() else read(reference)
            except (OSError, ValueError):
                result = None
            with lock:
                pending.pop(request_id,None)
                if not cancel.is_set():
                    quote = result.get("quote") if isinstance(result,dict) else None
                    if isinstance(quote,str) and result.get("reference")==reference:
                        send(request_id,result={"content":[{"type":"text","text":quote}],
                                                "structuredContent":{"reference":reference,"quote":quote}})
                    else:
                        send(request_id,result={"isError":True,"content":[{
                            "type":"text","text":"This exact passage is unavailable in the authorized workspace."}]})
        task = Thread(target=worker,daemon=True)
        pending[request_id] = cancel
        task.start()

    try:
        while True:
            line = source.readline(LIMIT+1)
            if not line:
                break
            if len(line)>LIMIT or not line.endswith(b"\n"):
                with lock:
                    send(None,code=-32700,message="Invalid or oversized MCP frame.")
                break
            try:
                packet=json.loads(line.decode("utf-8","strict"),object_pairs_hook=_pairs,parse_constant=_constant)
            except (ValueError,RecursionError):
                with lock:
                    send(None,code=-32700,message="Invalid JSON.")
                continue
            with lock:
                if (not isinstance(packet,dict) or packet.get("jsonrpc")!="2.0"
                        or not isinstance(packet.get("method"),str)
                        or not packet.keys() <= {"jsonrpc","id","method","params"}):
                    send(None,code=-32600)
                    continue
                method, params = packet["method"], packet.get("params",{})
                if "id" not in packet:
                    if method=="notifications/initialized" and negotiated and params=={}:
                        ready=True
                    if method=="notifications/cancelled" and isinstance(params,dict):
                        target=params.get("requestId")
                        if _id(target) and target in pending:
                            pending[target].set()
                    continue
                request_id=packet["id"]
                if not _id(request_id):
                    send(None,code=-32600)
                elif request_id in pending:
                    # Do not emit a second conflicting response for the same ID.
                    continue
                elif not isinstance(params,dict):
                    send(request_id,code=-32602,message="Invalid parameters.")
                elif method=="initialize":
                    if negotiated or not isinstance(params.get("protocolVersion"),str):
                        send(request_id,code=-32602,message="Unsupported initialization.")
                    else:
                        # This server implements this one revision; clients
                        # may disconnect if they cannot agree to it.
                        negotiated=True
                        send(request_id,result={"protocolVersion":VERSION,"capabilities":{"tools":{}},
                                                 "serverInfo":{"name":"productbrain","version":"0.0.3-dev"}})
                elif method=="ping" and negotiated:
                    send(request_id,result={})
                elif not ready:
                    send(request_id,code=-32002,message="Initialize the MCP session first.")
                elif method=="tools/list":
                    if (not params.keys() <= {"cursor","_meta"} or params.get("cursor") is not None
                            or "_meta" in params and not isinstance(params["_meta"],dict)):
                        send(request_id,code=-32602,message="This tool list is not paginated.")
                    else:
                        send(request_id,result={"tools":[TOOL]})
                elif method=="tools/call":
                    args=params.get("arguments")
                    ref=args.get("reference") if isinstance(args,dict) and args.keys()=={"reference"} else None
                    if (not params.keys() <= {"name","arguments","_meta"}
                            or "_meta" in params and not isinstance(params["_meta"],dict)
                            or params.get("name")!=TOOL["name"]
                            or not isinstance(ref,str) or not REFERENCE.fullmatch(ref)):
                        send(request_id,code=-32602,message="An exact reference to the read tool is required.")
                    elif pending:
                        send(request_id,code=-32000,message="Only one local read can be active.")
                    else:
                        start(request_id,ref)
                else:
                    send(request_id,code=-32601,message="Method is not available.")
    finally:
        with lock:
            for cancel in pending.values():
                cancel.set()
        # Outstanding network-free owner reads already have a bounded timeout.
        # Daemon workers cannot hold a dead client or start another writer.


def _grant(path):
    if not path.is_absolute():
        return None
    try:
        fd=os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd,"rb") as stream:
            st=os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                    or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or st.st_size not in (64,65)):
                return None
            raw=stream.read(66).removesuffix(b"\n")
            return raw.decode("ascii") if TOKEN.fullmatch(raw) else None
    except OSError:
        return None


def main():
    # Only the ordinary local client needs the workspace transport. The
    # exact shared stdio protocol can be used in a confined synthetic helper
    # without importing the owner service, storage or workspace modules.
    if __package__:
        from .context_transport import exchange
    else:
        from context_transport import exchange
    workspace=Path(os.environ.get("PB_CONTEXT_WORKSPACE",""))
    runtime=Path(os.environ.get("PB_CONTEXT_RUNTIME",""))
    grant=_grant(Path(os.environ.get("PB_MCP_LEASE_FILE","")))
    def read(ref):
        if grant is None:
            return None
        result=exchange(workspace,runtime,
                        {"version":1,"operation":"context.read","id":"mcp-read","args":{"reference":ref}},
                        grant,audience="mcp")
        return result.get("result") if isinstance(result,dict) and result.get("ok") is True else None
    serve(sys.stdin.buffer,sys.stdout,read)
    return 0
