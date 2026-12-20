"""Qualification only: one reviewed synthetic packet to one isolated native host."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_implementation_packet import preview_implementation_packet as preview
from smoke_linux_codex import codex, host_read, selected_tools, start_thread, TOOL
from smoke_linux_codex_broker import broker

PURPOSE = "inspect-implementation-packet-offline"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


@dataclass(frozen=True)
class Selection:
    """Test-only owner dispatch selection; never a permission or reusable credential."""
    receiver: str
    purpose: str
    query: str
    digest: str
    expiry: float

    def read(self, owner, receiver, purpose, reference, *, clock=monotonic):
        return self.read_preview(lambda query:preview(owner,query),receiver,purpose,reference,clock=clock)

    def read_preview(self, read_packet, receiver, purpose, reference, *, clock=monotonic):
        if not receiver or self.receiver != receiver or purpose != PURPOSE or self.purpose != purpose or clock() >= self.expiry:
            return {}
        query = json.loads(self.query)
        if query["citation"]["reference"] != reference:
            return {}
        fresh = read_packet(query)
        if fresh.get("state") != "implementation_packet" or fresh.get("packet_digest") != self.digest or clock() >= self.expiry:
            return {}
        packet = fresh["packet"]
        if (packet["transfer_allowed"] is not False or packet["decision"] != {
                "receipt":query["baseline_receipt"], "version":query["baseline_version"]}
                or packet["checks"].get("receipt") != query["check_receipt"]
                or packet["case"] != query["case_id"]):
            return {}
        return {"reference":reference,"quote":canonical(packet)}


def setup(workspace):
    """Disposable actual journals; explicit scripted owner judgment, not a model."""
    case=uuid4().hex
    with closing(DraftStore(workspace/"drafts-v1.sqlite3")) as drafts:
        base=drafts.initial()
        product,draft=base["product"],base["draft"]
        row={"id":case,"name":"Guest access","condition":"New guest","outcome":"Can comment without a paid seat"}
        saved=drafts.save(product,draft,0,{**base["body"],"active_case":case,"cases":[row]})
    path=workspace/"evidence-v1.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        reference=EvidenceStore(db).ingest(product,"PRIVATE-NAME.md",b"PRIVATE BYTES\r\nPaid editors keep access.\r\n")
    owner=ApprovalOwner(workspace,workspace_identity="native-qualification:"+uuid4().hex,session=uuid4().hex,
        clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
    locator={"reference":reference,"start_line":2,"end_line":2}
    inputs={"product":product,"case_id":case,"draft":draft,"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
            "locators":[locator],"metadata":{"conditions":[{"condition":"New guest"}],"outcome":row["outcome"],
                "protections":{"state":"recorded","items":["Paid editors keep access."]},
                "exclusions":{"state":"recorded","items":["Earlier invitations."]},
                "questions":{"state":"none","items":[]},"effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
    def approve(*, revise=False):
        payload=inputs if not revise else {**inputs,"metadata":{**inputs["metadata"],
            "questions":{"state":"recorded","items":["Confirm earlier invitations separately."]}}}
        ready=owner("prepare_baseline",payload)
        result=owner("approve_baseline",{**payload,"choice":"approve_selected","attempt":uuid4().hex,
                                         "review_digest":ready["review_digest"]})
        assert result["state"]=="recorded"
        return result
    accepted=approve()
    baseline={"product":product,"case_id":case,"baseline_receipt":accepted["receipt"]}
    check=CheckReviewOwner(owner)
    values={**baseline,"expected_comment":True,"expected_seats":10}
    ready=check("prepare_build_checks",values)
    approved=check("approve_build_checks",{**values,"choice":"approve_checks","attempt":uuid4().hex,
                                           "review_digest":ready["review_digest"]})
    assert approved["state"]=="reviewed_checks"
    return owner,{**baseline,"baseline_version":accepted["version"],"citation":locator,
                  "check_receipt":approved["check_receipt"]},approve


def select(owner, query, receiver, *, clock=monotonic):
    reviewed=preview(owner,query)
    assert reviewed["state"]=="implementation_packet" and query["check_receipt"]
    return Selection(receiver,PURPOSE,canonical(query),reviewed["packet_digest"],clock()+60)


def qualify(executable, root):
    project,profile,workspace=(root/name for name in ("project","profile","workspace"))
    for directory in (project,profile,workspace):
        directory.mkdir(mode=0o700)
    subprocess.run(["git","init","-q",str(project)],check=True,timeout=5,
                   env={"HOME":str(profile),"PATH":os.environ["PATH"],"GIT_CONFIG_NOSYSTEM":"1"})
    owner,query,approve=setup(workspace)
    reference=query["citation"]["reference"]
    receiver=uuid4().hex  # closure metadata for this single process, not proof of project/account identity
    selected=select(owner,query,receiver)
    now=monotonic
    worker=Path(__file__).with_name("smoke_linux_codex_broker_worker.py").resolve()
    addr=root/"broker.sock"
    (profile/"config.toml").write_text(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
           f'[mcp_servers.productbrain]\ncommand = {json.dumps(sys.executable)}\n'
           f'args = {json.dumps([str(worker),str(addr)])}\ncwd = {json.dumps(str(project))}\n'
           'startup_timeout_sec = 8\ntool_timeout_sec = 10\n',encoding="utf-8")
    with broker(addr,lambda ref:selected.read(owner,receiver,PURPOSE,ref,clock=now)) as (pin,records), \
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
        result=host_read(request,thread,reference)["structuredContent"]
        assert result=={"reference":reference,"quote":canonical(preview(owner,query)["packet"])}
        assert all(needle not in result["quote"] for needle in ("PRIVATE BYTES","PRIVATE-NAME.md",str(root)))
        assert host_read(request,thread,"0"*32+"#text").get("isError") is True
        now=lambda:selected.expiry
        assert host_read(request,thread,reference).get("isError") is True
        now=monotonic
        replacement=approve(revise=True)  # exact approval changes even though the selected locator does not
        assert replacement["receipt"]!=query["baseline_receipt"]
        assert host_read(request,thread,reference).get("isError") is True
        assert records==[("denied",False),("managed",True),("managed",False),("managed",False),("managed",False)]
    print("Pinned native Codex read exactly one inspected synthetic packet; unrelated process, wrong ref, expiry and changed receipt denied.")


def main():
    # The runner must isolate networking before this script can launch the host.
    assert os.environ.get("GITHUB_ACTIONS")=="true"
    assert os.environ.get("PB_PARENT_NET_NS")!=os.readlink("/proc/self/ns/net") and os.environ.get("PB_PARENT_NET_NS")
    assert all(line.split(":")[0].strip()=="lo" for line in Path("/proc/net/dev").read_text().splitlines()[2:])
    assert len(Path("/proc/net/route").read_text().splitlines())<=1
    with TemporaryDirectory(prefix="pb-impl-codex-",dir="/tmp") as temp:
        qualify(Path(sys.argv[1]).resolve(strict=True),Path(temp))


if __name__=="__main__":
    main()
