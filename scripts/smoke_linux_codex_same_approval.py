"""Hosted-only native Codex reader for an existing installed-UI approval.

No new workspace, no model turn, no file-copy authority, no approval/write path.
The driver supplies the live callable of the *same packaged owner* after cold start.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from engine.python.approved_agent_context import ReadBinding, read_context
from smoke_linux_codex import codex, host_read, selected_tools, start_thread, TOOL
from smoke_linux_codex_broker import broker


@contextmanager
def approved_host(executable, root, profile, project, owner, binding):
    """Same 910006c managed child contract, dynamic source only."""
    addr=root/"broker.sock"
    worker=Path(__file__).with_name("smoke_linux_codex_broker_worker.py").resolve()
    (profile/"config.toml").write_text(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
        '[mcp_servers.productbrain]\n'
        f'command = {json.dumps(sys.executable)}\n'
        f'args = {json.dumps([str(worker),str(addr)])}\n'
        f'cwd = {json.dumps(str(project))}\n'
        'startup_timeout_sec = 8\ntool_timeout_sec = 10\n',encoding="utf-8")
    with broker(addr,lambda ref:read_context(owner,binding,ref)) as (pin,records), \
            codex(executable,profile,project,on_start=pin) as (request,version):
        thread=start_thread(request,project)
        if TOOL not in selected_tools(request,thread):
            raise RuntimeError("The native Codex tool was not exposed.")
        yield addr,lambda ref:host_read(request,thread,ref),records,version


def verify_projection(reply, *, scope, approval, pin):
    """Exact expected structured context, excluding raw evidence/user details."""
    selection=approval["selection"]
    metadata=selection["metadata"]
    value=reply.get("structuredContent")
    expected={
        "schema":"productbrain-managed-baseline-v1", "case":scope["case_id"],
        "decision":{"receipt":approval["receipt"],"version":approval["version"]},
        **{key:metadata[key] for key in ("conditions","outcome","protections","exclusions","questions")},
        "citation":{key:pin[key] for key in ("reference","start_line","end_line")},
        "scope_limits":"This is the selected approved case, not an evaluation of other customers.",
    }
    if (reply.get("isError") or not isinstance(value,dict) or set(value)!={"reference","quote"} or
            value["reference"]!=pin["reference"] or json.loads(value["quote"])!=expected):
        raise RuntimeError("Native Codex did not read the exact approved context projection.")


def qualify_same_approval(executable, *, owner, scope, approval, reference, visible_receipt):
    """Run only from the unmarked same-profile installed approval test."""
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("PB_ORDINARY_CODEX_CHAIN_SMOKE")!="1":
        raise RuntimeError("Same-profile native Codex qualification requires the hosted opt-in.")
    if not executable.is_file() or not os.access(executable,os.X_OK):
        raise RuntimeError("The pinned offline Codex executable is unavailable.")
    selected=approval["selection"]["basis"]
    pins=selected["pins"]
    if (approval["state"]!="accepted" or approval["receipt"]!=visible_receipt or
            (selected["product"],selected["case_id"])!=(scope["product"],scope["case_id"]) or
            len(pins)!=1 or pins[0]["reference"]!=reference):
        raise RuntimeError("Installed receipt could not be bound to the one selected exact citation.")
    pin=pins[0]
    other=("0" if reference[0]!="0" else "1")+reference[1:]
    with TemporaryDirectory(prefix="pb-same-codex-",dir="/tmp") as temp:
        root=Path(temp)
        profile,project=root/"profile",root/"project"
        profile.mkdir(mode=0o700);project.mkdir(mode=0o700)
        subprocess.run(["git","init","-q",str(project)],check=True,capture_output=True,timeout=5,
                       env={"HOME":str(profile),"PATH":os.environ["PATH"],"GIT_CONFIG_NOSYSTEM":"1"})
        binding=ReadBinding(scope["product"],scope["case_id"],visible_receipt,approval["version"],reference,monotonic()+60)
        with approved_host(executable,root,profile,project,owner,binding) as (address,read,events,version):
            # Same unbound-process negative as the prior hosted probe, against
            # the exact approved ref; no data is read from a foreign profile.
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as unbound:
                unbound.settimeout(2)
                unbound.connect(str(address))
                unbound.sendall(json.dumps({"reference":reference}).encode("ascii")+b"\n")
                with unbound.makefile("rb") as stream:
                    if json.loads(stream.readline(256))!={}:
                        raise RuntimeError("The exact context reached an unbound process.")
            verify_projection(read(reference),scope=scope,approval=approval,pin=pin)
            if read(other).get("isError") is not True or events!=[("denied",False),("managed",True),("managed",False)]:
                raise RuntimeError("Managed native Codex crossed the exact approved reference boundary.")
            if not isinstance(version,str) or "0.172.0" not in version:
                raise RuntimeError("Unexpected native Codex host version.")
