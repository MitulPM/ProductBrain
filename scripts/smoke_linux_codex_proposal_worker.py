"""Disposable MCP fixture: one synthetic stage operation, no authority of its own."""
import json
import os
import re
import socket
import sys

TOOL = "productbrain_stage_synthetic_proposal"
LIMIT = 8192
SCHEMA = {
    "name": TOOL,
    "description": "Stage one synthetic proposal in this disposable qualification only.",
    "inputSchema": {"type": "object", "additionalProperties": False,
                    "required": ["assignment_id", "wording"],
                    "properties": {"assignment_id": {"type":"string","pattern":"^[a-f0-9]{32}$"},
                                   "wording": {"type":"string","minLength":1,"maxLength":1024}}},
    "annotations": {"readOnlyHint":False,"destructiveHint":False,"openWorldHint":False},
}


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key.")
        result[key] = value
    return result


def valid(value):
    return (type(value) is dict and set(value)=={"assignment_id","wording"}
            and type(value["assignment_id"]) is str and re.fullmatch(r"[a-f0-9]{32}",value["assignment_id"])
            and type(value["wording"]) is str and 1 <= len(value["wording"]) <= 1024
            and bool(value["wording"].strip()) and "\0" not in value["wording"])


def stage_socket(path, value):
    """Forward only the typed local payload; never expand into workspace paths."""
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(path)
            wire=json.dumps(value,ensure_ascii=False).encode("utf-8")
            if len(wire)+1>LIMIT:
                return False
            client.sendall(wire+b"\n")
            with client.makefile("rb") as stream:
                line=stream.readline(129)
            return len(line)<=128 and line.endswith(b"\n") and json.loads(line,object_pairs_hook=object_pairs)=={"state":"staged"}
    except (OSError,ValueError):
        return False


def serve(source, sink, stage):
    negotiated=False
    ready=False
    while True:
        frame=source.readline(LIMIT+1)
        if not frame:
            return
        if len(frame)>LIMIT or not frame.endswith(b"\n"):
            return
        try:
            request=json.loads(frame,object_pairs_hook=object_pairs)
            if type(request) is not dict or request.get("jsonrpc")!="2.0":
                return
            method=request.get("method")
            params=request.get("params",{})
            if method=="notifications/initialized" and "id" not in request and negotiated:
                ready=True
            if "id" not in request:
                continue
            rid=request["id"]
            if type(rid) not in (str,int) or len(str(rid))>96 or type(params) is not dict:
                return
            response={"id":rid,"jsonrpc":"2.0"}
            if method=="initialize" and not negotiated:
                negotiated=True
                response["result"]={"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                                    "serverInfo":{"name":"productbrain-proposal-fixture","version":"1"}}
            elif ready and method=="tools/list" and params.keys() <= {"cursor","_meta"} and params.get("cursor") is None and isinstance(params.get("_meta",{}),dict):
                response["result"]={"tools":[SCHEMA]}
            elif ready and method=="tools/call":
                good=(params.keys() <= {"name","arguments","_meta"} and params.get("name")==TOOL
                      and isinstance(params.get("_meta",{}),dict)
                      and valid(params.get("arguments")) and stage(params["arguments"]))
                response["result"]={"content":[{"type":"text","text":"Staged for review." if good else "Unavailable."}],
                                    **({"structuredContent":{"state":"staged"}} if good else {"isError":True})}
            elif ready and method=="ping":
                response["result"]={}
            else:
                response["error"]={"code":-32601,"message":"Unavailable."}
            sink.write(json.dumps(response,ensure_ascii=True)+"\n")
            sink.flush()
        except (UnicodeError, ValueError, TypeError, RecursionError):
            return


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("PB_TEST_TYPED_PROPOSAL_WORKER")!="1" or len(sys.argv)!=2:
        raise SystemExit("Disposable CI qualification only.")
    serve(sys.stdin.buffer,sys.stdout,lambda value:stage_socket(sys.argv[1],value))
