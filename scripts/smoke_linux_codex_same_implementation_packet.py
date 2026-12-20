"""Hosted verification of the exact installed-visible packet; not a transport feature."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from smoke_linux_codex import codex, host_read, selected_tools, start_thread, TOOL
from smoke_linux_codex_broker import broker
from smoke_linux_codex_implementation_packet import PURPOSE, Selection, canonical


def qualify_same_implementation_packet(executable, *, read_packet, scope, approval,
                                       reference, visible_receipt, check_receipt, checks):
    parent=os.environ.get("PB_ORDINARY_PARENT_NET_NS")
    if (os.environ.get("GITHUB_ACTIONS")!="true"
            or os.environ.get("PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE")!="1"
            or not parent or parent==os.readlink("/proc/self/ns/net")
            or any(line.split(":")[0].strip()!="lo" for line in Path("/proc/net/dev").read_text().splitlines()[2:])
            or len(Path("/proc/net/route").read_text().splitlines())>1):
        raise RuntimeError("Hosted, network-isolated installed packet qualification required.")
    basis=approval["selection"]["basis"]
    pins=basis["pins"]
    if (approval["state"]!="accepted" or approval["receipt"]!=visible_receipt
            or (basis["product"],basis["case_id"])!=(scope["product"],scope["case_id"])
            or len(pins)!=1 or pins[0]["reference"]!=reference
            or checks.get("state")!="reviewed_checks" or checks.get("baseline_receipt")!=visible_receipt
            or checks.get("baseline_version")!=approval["version"] or not check_receipt
            or checks.get("check_receipt")!=check_receipt):
        raise RuntimeError("Visible installed receipt and one exact citation are required.")
    citation={key:pins[0][key] for key in ("reference","start_line","end_line")}
    query={**scope,"baseline_receipt":visible_receipt,"baseline_version":approval["version"],
           "citation":citation,"check_receipt":check_receipt}
    inspected=read_packet(query)
    metadata=approval["selection"]["metadata"]
    expected={"schema":"productbrain-local-implementation-v1","case":scope["case_id"],
              "decision":{"receipt":visible_receipt,"version":approval["version"]},
              "citation":citation,"transfer_allowed":False,
              "checks":{"state":"reviewed","receipt":check_receipt,
                        "expected_comment":checks["expected_comment"],"expected_seats":checks["expected_seats"]},
              **{key:metadata[key] for key in ("conditions","outcome","protections","exclusions","questions")}}
    if inspected.get("state")!="implementation_packet" or inspected.get("packet")!=expected:
        raise RuntimeError("Cold installed owner did not prepare the exact reviewed packet.")
    # This is an explicit test selection for this one isolated managed process,
    # not a grant created by the baseline/check receipts or evidence of user dispatch.
    receiver=uuid4().hex
    selected=Selection(receiver,PURPOSE,canonical(query),inspected["packet_digest"],monotonic()+60)
    now=monotonic
    other=("0" if reference[0]!="0" else "1")+reference[1:]
    with TemporaryDirectory(prefix="pb-joined-packet-",dir="/tmp") as temp:
        root=Path(temp)
        profile,project=root/"profile",root/"project"
        profile.mkdir(mode=0o700);project.mkdir(mode=0o700)
        subprocess.run(["git","init","-q",str(project)],check=True,timeout=5,capture_output=True,
                       env={"HOME":str(profile),"PATH":os.environ["PATH"],"GIT_CONFIG_NOSYSTEM":"1"})
        addr=root/"broker.sock"
        worker=Path(__file__).with_name("smoke_linux_codex_broker_worker.py").resolve()
        (profile/"config.toml").write_text(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
           f'[mcp_servers.productbrain]\ncommand = {json.dumps(sys.executable)}\n'
           f'args = {json.dumps([str(worker),str(addr)])}\ncwd = {json.dumps(str(project))}\n'
           'startup_timeout_sec = 8\ntool_timeout_sec = 10\n',encoding="utf-8")
        with broker(addr,lambda ref:selected.read_preview(read_packet,receiver,PURPOSE,ref,clock=now)) as (pin,records), \
               codex(executable,profile,project,on_start=pin) as (request,version):
            assert "0.172.0" in version and "alpha" not in version
            thread=start_thread(request,project)
            assert TOOL in selected_tools(request,thread)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as unbound:
                unbound.settimeout(2)
                unbound.connect(str(addr))
                unbound.sendall(canonical({"reference":reference}).encode()+b"\n")
                with unbound.makefile("rb") as stream:
                    assert json.loads(stream.readline(256))=={}
            reply=host_read(request,thread,reference)
            assert not reply.get("isError") and reply["structuredContent"]=={
                "reference":reference,"quote":canonical(expected)}
            assert host_read(request,thread,other).get("isError") is True
            now=lambda:selected.expiry
            assert host_read(request,thread,reference).get("isError") is True
            assert records==[("denied",False),("managed",True),("managed",False),("managed",False)]
    assert read_packet(query)==inspected
