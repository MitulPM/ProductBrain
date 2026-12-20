"""Headless stdio client for the already-running private owner; no workspace writes."""
import os
from pathlib import Path
import secrets
import socket
import sys

if __package__:
    from .context_stdio import run
    from .operations import _error
    from .workspace_service import _read_identity
    from .workspace_lock import _open_directory
    from .workspace_ipc import MAX_DESKTOP_FRAME, TIMEOUT, LocalPeerError, _base, _read_frame, _require_peer, _send_frame
else:
    from context_stdio import run
    from operations import _error
    from workspace_service import _read_identity
    from workspace_lock import _open_directory
    from workspace_ipc import MAX_DESKTOP_FRAME, TIMEOUT, LocalPeerError, _base, _read_frame, _require_peer, _send_frame


def exchange(workspace, runtime, request, grant, *, audience="cli"):
    try:
        if audience not in ("cli","mcp") or not workspace.is_absolute() or not runtime.is_absolute():
            return _error("denied")
        fd = _open_directory(workspace)
        try:
            identity = _read_identity(fd)
            nonce = secrets.token_hex(16)
            common = {**_base(identity), "nonce":nonce}
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.settimeout(TIMEOUT)
                conn.connect(str(runtime / (identity.incarnation + ".sock")))
                _require_peer(conn,pid=identity.pid)
                operation = audience + "_context_read"
                _send_frame(conn,{**common,"operation":operation,
                                  "value":{"request":request,"grant":grant}},MAX_DESKTOP_FRAME)
                packet = _read_frame(conn,MAX_DESKTOP_FRAME)
                if packet != {**common,"operation":operation+"_result","value":packet.get("value")}:
                    return _error("denied")
                return packet["value"]
        finally:
            os.close(fd)
    except (OSError,LocalPeerError,KeyError,ValueError):
        return _error("denied")


def main():
    workspace = Path(os.environ.get("PB_CONTEXT_WORKSPACE",""))
    runtime = Path(os.environ.get("PB_CONTEXT_RUNTIME",""))
    return run(sys.stdin.buffer,sys.stdout,sys.stderr,
               lambda query,grant:exchange(workspace,runtime,query,grant))
