"""Test-only standard MCP callback for the future confined synthetic recipient.

No ordinary workspace, token, agent launch or provider access. A separate
verified stock service would install this exact source and the existing MCP
module's committed imports inside its immutable root. No command-line entry
is enabled until that service and broker admission are qualified.
"""
import base64
import binascii
import json
import os
from pathlib import Path
import re
import socket
import stat

BROKER = Path("/run/productbrain-context/broker.sock")
PRODUCT = "product"  # Disposable proof only; not a real workspace identity.
REFERENCE = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
FIELDS = ("bytes", "reference")
MAX_REPLY = 16384


def request(reference):
    if type(reference) is not str or not REFERENCE.fullmatch(reference):
        return None
    return json.dumps({"operation":"read_evidence","product":PRODUCT,
                       "reference":reference,"fields":list(FIELDS)},
                      separators=(",",":"),sort_keys=True).encode("ascii")


def response(raw, reference):
    if type(raw) is not bytes or not 0<len(raw)<=MAX_REPLY:
        return None
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ValueError("invalid response")
            value[key]=item
        return value
    try:
        value=json.loads(raw,object_pairs_hook=unique)
        if type(value) is not dict or set(value)!={"state","passage"} or value["state"]!="passage":
            return None
        passage=value["passage"]
        if (type(passage) is not dict or set(passage)!=set(FIELDS)
                or passage["reference"]!=reference or type(passage["bytes"]) is not str):
            return None
        quote=base64.b64decode(passage["bytes"],validate=True).decode("utf-8","strict")
        # No additional fields, owner metadata or captions enter MCP.
        if not quote or len(quote.encode("utf-8"))>8192:
            return None
        return {"reference":reference,"quote":quote}
    except (ValueError,UnicodeError,binascii.Error,RecursionError):
        return None


def bound_request(binding,reference):
    try:
        if __package__:
            from engine.python.protected_mcp_wire import request as encode_request
        else:
            from protected_mcp_wire import request as encode_request
        return encode_request(binding,reference)
    except ValueError:return None


def read_from_connected(peer,reference,*,binding=None):
    # Called by a future fixed, authenticated helper inside the confined
    # service. The broker performs authoritative scope/revoke checks.
    if binding is None:
        raw=request(reference)  # source-only synthetic fixture, never connect_fixed
    else:
        raw=bound_request(binding,reference)
    if raw is None:
        return None
    try:
        if peer.family != socket.AF_UNIX or peer.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)!=socket.SOCK_SEQPACKET:
            return None
        if peer.send(raw)!=len(raw):
            return None
        data,ancillary,flags,_=peer.recvmsg(MAX_REPLY+1,0)
        if ancillary or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC):
            return None
        return response(data,reference)
    except (OSError,ValueError):
        return None


def connect_fixed(reference,binding):
    # A future independently reviewed root marker and service guard must
    # precede this function; it is not reachable via a CLI or normal owner.
    if bound_request(binding,reference) is None:
        return None
    try:
        if (os.getuid(),os.geteuid(),os.getgid(),os.getegid())!=(65533,)*4:
            return None
        if BROKER.resolve(strict=True)!=BROKER or not stat.S_ISSOCK(BROKER.lstat().st_mode):
            return None
        with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(3)
            peer.connect(str(BROKER))
            return read_from_connected(peer,reference,binding=binding)
    except (OSError,ValueError):
        return None


def serve_fixed(source,sink,server,binding):
    # Explicit test seam; pass exact existing mcp_stdio.serve from verified
    # root image in future. No caller-selected executable or arbitrary path.
    return server(source,sink,lambda reference:connect_fixed(reference,binding))


# No service or ordinary route is enabled. Future exact supervised guest
# preflight must qualify the immutable source root and peer namespace first.
MCP_HELPER_REVIEWED=False


def main():
    import sys
    if (not MCP_HELPER_REVIEWED or Path(__file__).resolve()!=Path("/opt/productbrain/mcp_helper.py")
            or (os.getuid(),os.geteuid(),os.getgid(),os.getegid())!=(65533,)*4):
        return 3
    # Only the immutable verified root may supply these two protocol modules.
    sys.path.insert(0,"/opt/productbrain")
    from protected_recipient_service import read_binding
    from mcp_stdio import serve
    try:binding=read_binding()
    except (OSError,ValueError):return 3
    serve_fixed(sys.stdin.buffer,sys.stdout,serve,binding)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
