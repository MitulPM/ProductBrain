"""Own one workspace for the lifetime of a supervising process's stdin."""
import json
from pathlib import Path
import select
import sys

if __package__:
    from .workspace_ipc import (
        LocalPeerError, _pair_map, open_listener, owner_identity, serve_hello,
    )
    from .workspace_lock import UnsafeWorkspace, WorkspaceBusy, own_workspace
else:
    from workspace_ipc import (
        LocalPeerError, _pair_map, open_listener, owner_identity, serve_hello,
    )
    from workspace_lock import UnsafeWorkspace, WorkspaceBusy, own_workspace

MAX_BOOT_BYTES = 4096


def _boot(stream):
    data = stream.readline(MAX_BOOT_BYTES + 1)
    if not data.endswith(b"\n") or len(data) > MAX_BOOT_BYTES:
        raise LocalPeerError("The workspace request is incomplete or too large.")
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_pair_map)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise LocalPeerError("The workspace request is malformed.") from exc
    if (
        not isinstance(result, dict)
        or result.keys() != {"workspace", "runtime"}
        or any(not isinstance(value, str) or "\x00" in value or not Path(value).is_absolute()
               for value in result.values())
    ):
        raise LocalPeerError("Expected explicit absolute workspace and runtime directories.")
    return result


def _report(report, **data):
    report.write(json.dumps(data, separators=(",", ":")) + "\n")
    report.flush()


def run(stream=None, report=None):
    """The private pipe provides startup input and a parent-liveness lease."""
    stream = sys.stdin.buffer if stream is None else stream
    report = sys.stdout if report is None else report
    try:
        target = _boot(stream)
        fd = stream.fileno()
        with own_workspace(target["workspace"]) as workspace_fd:
            identity = owner_identity(workspace_fd)
            with open_listener(target["runtime"], identity) as (listener, endpoint):
                _report(report, state="owned", workspace=identity.workspace,
                        incarnation=identity.incarnation, pid=identity.pid,
                        endpoint=str(endpoint))
                while True:
                    readable, _, _ = select.select([fd, listener], [], [])
                    # Any further input, including EOF on parent exit, ends this
                    # lease. No command or policy operation on the parent pipe.
                    if fd in readable:
                        return 0
                    if listener in readable:
                        try:
                            serve_hello(listener, identity)
                        except (LocalPeerError, TimeoutError, ConnectionError):
                            continue
    except WorkspaceBusy:
        _report(report, state="busy")
        return 3
    except (LocalPeerError, UnsafeWorkspace, OSError):
        _report(report, state="unavailable")
        return 2
