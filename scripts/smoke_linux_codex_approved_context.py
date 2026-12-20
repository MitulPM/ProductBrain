"""Actual native Codex read of a real approval in an offline disposable owner.

The harness makes the explicit owner calls with fictional inputs; it is not
a model turn, automatic product approval, ordinary host grant or public dispatch.
"""
from contextlib import closing
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from time import monotonic
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.python.approval_owner import ApprovalOwner
from engine.python.approved_agent_context import ReadBinding,read_context
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from smoke_linux_codex import codex,host_read,selected_tools,start_thread,TOOL
from smoke_linux_codex_broker import broker


def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true","Only a disposable CI runner qualifies this host."
    executable=Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="pb-approved-",dir="/tmp") as temp:
        root=Path(temp)
        project,profile,workspace=(root/name for name in ("project","profile","workspace"))
        for directory in (project,profile,workspace):
            directory.mkdir(mode=0o700)
        subprocess.run(["git","init","-q",str(project)],check=True)
        with closing(DraftStore(workspace/"drafts-v1.sqlite3")) as drafts:
            base=drafts.initial()
            product,draft=base["product"],base["draft"]
            case_id=base["body"]["active_case"]
            case={"id":case_id,"name":"Next guest invitation","condition":"Guest invited after the change.",
                  "outcome":"Guest can comment without a paid seat."}
            saved=drafts.save(product,draft,0,{**base["body"],"cases":[case]})
        source_path=workspace/"evidence-v1.sqlite3"
        with closing(sqlite3.connect(source_path)) as db:
            reference=EvidenceStore(db).ingest(product,"Guest restrictions.md",
                b"Guest comments are allowed.\r\nExisting paid editors retain editing.\r\n")
        owner=ApprovalOwner(workspace,workspace_identity="qualification:"+sha256(str(root).encode()).hexdigest(),
                            session=uuid4().hex)
        data={"product":product,"case_id":case_id,"draft":draft,"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
              "locators":[{"reference":reference,"start_line":2,"end_line":2}],
              "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                 "protections":{"state":"recorded","items":["Existing paid editors retain editing."]},
                 "exclusions":{"state":"recorded","items":["Earlier guest invitations."]},
                 "questions":{"state":"recorded","items":["Earlier invitations require separate judgment."]},
                 "effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
        proposed=owner("prepare_baseline",data)
        assert proposed["state"]=="review_required"
        assert not (workspace/"local-approvals-v1.sqlite3").exists()
        accepted=owner("approve_baseline",{**data,"choice":"approve_selected","attempt":uuid4().hex,
                                            "review_digest":proposed["review_digest"]})
        assert accepted["state"]=="recorded"
        binding=ReadBinding(product,case_id,accepted["receipt"],accepted["version"],reference,monotonic()+65)
        addr=root/"broker.sock"
        worker=Path(__file__).with_name("smoke_linux_codex_broker_worker.py").resolve()
        (profile/"config.toml").write_text(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
                  '[mcp_servers.productbrain]\n'
                  f'command = {json.dumps(sys.executable)}\n'
                  f'args = {json.dumps([str(worker),str(addr)])}\n'
                  f'cwd = {json.dumps(str(project))}\n'
                  'startup_timeout_sec = 8\ntool_timeout_sec = 10\n')
        with broker(addr,lambda ref:read_context(owner,binding,ref)) as (pin,records), codex(executable,profile,project,on_start=pin) as (request,version):
            thread=start_thread(request,project)
            assert TOOL in selected_tools(request,thread)
            reply=host_read(request,thread,reference)
            result=reply.get("structuredContent",{})
            packet=json.loads(result["quote"])
            assert (result["reference"],packet["case"],packet["decision"])==(reference,case_id,
                {"receipt":accepted["receipt"],"version":accepted["version"]})
            assert packet["outcome"]==case["outcome"] and packet["protections"]==data["metadata"]["protections"]
            assert packet["exclusions"]==data["metadata"]["exclusions"] and packet["questions"]==data["metadata"]["questions"]
            assert packet["citation"]=={"reference":reference,"start_line":2,"end_line":2}
            assert set(packet)=={"schema","case","decision","conditions","outcome","protections","exclusions","questions","citation","scope_limits"}
            wrong_ref=uuid4().hex+"#text"
            assert host_read(request,thread,wrong_ref).get("isError") is True
            # A legitimate local correction blocks the same original ref even
            # while the same real host and local transport binding remain alive.
            with closing(sqlite3.connect(source_path)) as db:
                EvidenceStore(db).ingest(product,"Guest restrictions.md",b"Corrected scope is under review.\n",reference)
            assert host_read(request,thread,reference).get("isError") is True
            assert records==[("managed",True),("managed",False),("managed",False)],records
            print(f"Actual offline Codex {version} read one real disposable approval and exact citation; crossed ref and revised evidence denied. Scripted calls, no model or user grant.",flush=True)


if __name__=="__main__":
    main()
