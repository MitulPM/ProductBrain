"""Hosted native transport witness. Test driver input, never model authorship."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from engine.python.agent_reply import Binding, Session
from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_implementation_packet import preview_implementation_packet
from engine.python.local_jobs import LocalJobs
from engine.python.local_proposal_staging import ProposalStaging, read_owner_candidate, save_owner_proposal_to_draft
from engine.python.local_recipient_assignment import BoundRecipient, RecipientAssignments, resolve_assignment_scope
from smoke_linux_codex import codex, selected_tools, start_thread
from smoke_linux_codex_proposal_broker import proposal_broker
from smoke_linux_codex_proposal_worker import TOOL, stage_socket
from smoke_linux_codex_same_implementation_packet import qualify_same_implementation_packet
from test_observed_guest_billing import run_disposable_canaries


def exercise(executable):
    parent=os.getenv("PB_PARENT_NET")
    if (os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("PB_TEST_TYPED_PROPOSAL_NATIVE")!="1"
            or not parent or parent==os.readlink("/proc/self/ns/net")
            or any(line.split(":")[0].strip()!="lo" for line in Path("/proc/net/dev").read_text().splitlines()[2:])
            or len(Path("/proc/net/route").read_text().splitlines())>1):
        raise RuntimeError("Explicit hosted network-isolated fixture required.")
    with TemporaryDirectory(prefix="pb-typed-proposal-",dir="/tmp") as temp:
        root=Path(temp)
        profile,project=root/"profile",root/"project"
        for item in (profile,project):
            item.mkdir(mode=0o700)
        subprocess.run(["git","init","-q",str(project)],check=True,timeout=5,capture_output=True,
                       env={"HOME":str(profile),"PATH":os.environ["PATH"],"GIT_CONFIG_NOSYSTEM":"1"})
        word="A newly invited guest can add one comment without a new seat."
        baseline="A newly invited guest can view without a new seat."
        today=[datetime(2026,12,20,12,tzinfo=timezone.utc)]
        clock=lambda:today[0]
        time_ms=lambda:int(monotonic()*1000)
        draft_path=root/"drafts-v1.sqlite3"
        with closing(DraftStore(draft_path)) as drafts:
            empty=drafts.initial()
            group=empty["body"]["active_case"]
            body={"title":"Guest collaboration","active_case":group,"cases":[
                {"id":group,"name":"New guests","condition":"Newly invited","outcome":baseline}]}
            saved=drafts.save(empty["product"],empty["draft"],0,body)
        product=saved["product"]
        with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
            source=EvidenceStore(db).ingest(product,"Invitations.txt",b"Existing paid editors retain access.\n")
        pin={"reference":source,"start_line":None,"end_line":None}
        case={"product":product,"case_id":group}
        owner=ApprovalOwner(root,workspace_identity="synthetic:assigned-project",session=uuid4().hex,clock=clock)
        choice={**case,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                "locators":[pin],"metadata":{"conditions":[{"condition":"Newly invited"}],"outcome":baseline,
                "protections":{"state":"recorded","items":["Existing paid editors retain access."]},
                "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                "effective_from":(clock()-timedelta(hours=1)).isoformat().replace("+00:00","Z"),
                "effective_end":{"state":"open"}}}
        initial=owner("prepare_baseline",choice)
        decision=owner("approve_baseline",{**choice,"choice":"approve_selected","attempt":uuid4().hex,
                                          "review_digest":initial["review_digest"]})
        assert decision["state"]=="recorded"
        query={**case,"baseline_receipt":decision["receipt"],"baseline_version":decision["version"],
               "citation":pin,"check_receipt":None}
        inspected=preview_implementation_packet(owner,query)
        assert inspected["state"]=="implementation_packet" and inspected["packet"]["transfer_allowed"] is False
        recipient=BoundRecipient(uuid4().hex,sha256(str(project).encode()).hexdigest(),frozenset({"stage-proposal"}))
        def live():
            with closing(DraftStore(draft_path)) as drafts:
                return resolve_assignment_scope(owner,drafts,query,inspected["packet_digest"],recipient,"stage-proposal")
        chosen=live()
        assert chosen is not None
        binding=Binding(chosen.workspace,product,saved["revision"],chosen.packet_digest,recipient.recipient,(group,))
        def approved():
            timestamp=clock().isoformat().replace("+00:00","Z")
            return owner("read_baseline",{**case,"recorded_at":timestamp,"effective_at":timestamp})
        saved_approval=approved()
        jobstore,assignments_path=root/"proposals.sqlite3",root/"assignments.sqlite3"
        addr=root/"proposal.sock"
        worker=Path(__file__).with_name("smoke_linux_codex_proposal_worker.py").resolve()
        (profile/"config.toml").write_text(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
          f'[mcp_servers.productbrain]\ncommand = {json.dumps(sys.executable)}\n'
          f'args = {json.dumps([str(worker),str(addr)])}\ncwd = {json.dumps(str(project))}\n'
          'startup_timeout_sec = 8\ntool_timeout_sec = 10\n'
          '[mcp_servers.productbrain.env]\nGITHUB_ACTIONS = "true"\nPB_TEST_TYPED_PROPOSAL_WORKER = "1"\n',encoding="utf-8")
        with closing(sqlite3.connect(assignments_path,isolation_level=None)) as conn:
            journal=RecipientAssignments(conn,time_ms)
            expires=time_ms()+55000
            preparation=journal.prepare(chosen,expires)
            job=journal.confirm(chosen,expires,choice="confirm-one-recipient-effect",
                                review_digest=preparation,attempt=uuid4().hex)["assignment"]
        def resolve(key):
            return (binding,approved()) if key==job and live()==chosen else None
        def stage(value):
            if value["assignment_id"]!=job or live()!=chosen:
                return False
            with closing(sqlite3.connect(jobstore,isolation_level=None)) as db,\
                 closing(sqlite3.connect(assignments_path,isolation_level=None)) as conn:
                jobs=LocalJobs(db,time_ms)
                journal=RecipientAssignments(conn,time_ms)
                if journal.reserve(job,live())["state"]!="reserved":
                    return False
                session=Session(chosen.workspace,product,binding.agent,frozenset({"stage-proposal"}),frozenset({group}),expires)
                adapter=ProposalStaging(jobs,resolve,session)
                adapter.open(job)
                lease=jobs.claim(job,10000)
                result=adapter.submit(session,lease,{"work":job,"claim":lease.fence,"packet":binding.packet,
                                                     "case":group,"outcome":value["wording"]})
                return result["state"]=="pending-review"
        arguments={"assignment_id":job,"wording":word}
        with proposal_broker(addr,stage) as register, codex(executable,profile,project,on_start=register) as (call,version):
            assert "0.172.0" in version and "alpha" not in version
            thread=start_thread(call,project)
            assert selected_tools(call,thread)=={TOOL}
            assert not stage_socket(str(addr),arguments) and not jobstore.exists()
            def typed(value):
                return call("mcpServer/tool/call",{"threadId":thread,"server":"productbrain","tool":TOOL,
                                                    "arguments":value})["result"]
            assert typed({**arguments,"assignment_id":uuid4().hex}).get("isError") is True
            assert typed({**arguments,"approved":True}).get("isError") is True
            assert not jobstore.exists()
            assert typed(arguments).get("structuredContent")=={"state":"staged"}
            assert typed(arguments).get("isError") is True
        with closing(sqlite3.connect(jobstore,isolation_level=None)) as reopened,\
             closing(DraftStore(draft_path)) as drafts:
            assert read_owner_candidate(LocalJobs(reopened,time_ms),resolve,job)=={
                "state":"pending-review","candidate":{"outcome":word}}
            assert reopened.execute("SELECT count(*) FROM results").fetchone()==(1,)
            assert drafts.read(product,saved["draft"])=={**saved,"body":body}
            assert approved()==saved_approval and preview_implementation_packet(owner,query)==inspected
            print("PRODUCTBRAIN_NATIVE_SYNTHETIC_PROPOSAL_TRANSPORT_PASS",flush=True)

            # Separate scripted local-owner decision, never an MCP operation.
            from engine.python.local_proposal_staging import plan_owner_draft_adoption
            planner=LocalJobs(reopened,time_ms)
            offered=plan_owner_draft_adoption(planner,resolve,job,lambda:drafts.read(product,saved["draft"]))
            assert offered["comparison"]["proposal"]=={"status":"not-approved","outcome":word}
            intent={"choice":"use_proposal_in_draft","review_digest":offered["review_digest"]}
            saved_change=save_owner_proposal_to_draft(planner,resolve,job,drafts,intent)
            assert saved_change["state"]=="saved-to-draft"
            new=saved_change["draft"]
            assert new["revision"]==saved["revision"]+1 and approved()==saved_approval
            assert save_owner_proposal_to_draft(planner,resolve,job,drafts,intent)=={"state":"unavailable"}
        today[0]+=timedelta(seconds=1)
        replacement={**choice,"draft_revision":new["revision"],"draft_receipt":new["receipt"],
                     "metadata":{**choice["metadata"],"outcome":word}}
        approval_preview=owner("prepare_baseline",replacement)
        assert approval_preview["state"]=="review_required"
        revised=owner("approve_baseline",{**replacement,"choice":"approve_selected","attempt":uuid4().hex,
                                        "review_digest":approval_preview["review_digest"]})
        assert revised["state"]=="recorded" and revised["version"]==decision["version"]+1
        assert preview_implementation_packet(owner,query)=={"state":"unavailable"}
        check_owner=CheckReviewOwner(owner)
        must_match={**case,"baseline_receipt":revised["receipt"],"expected_comment":True,"expected_seats":10}
        preview=check_owner("prepare_build_checks",must_match)
        checks=check_owner("approve_build_checks",{**must_match,"choice":"approve_checks","attempt":uuid4().hex,
                                                  "review_digest":preview["review_digest"]})
        receipt=checks["check_receipt"]
        checked=check_owner("read_build_checks",{**case,"baseline_receipt":revised["receipt"],"check_receipt":receipt})
        assert checked["state"]=="reviewed_checks"
        active=approved()
        # The second host is independently pinned by the existing packet witness.
        # Neither test host is a real model session or an ordinary recipient grant.
        qualify_same_implementation_packet(executable,read_packet=lambda payload:preview_implementation_packet(owner,payload),
                                           scope=case,approval=active,reference=source,visible_receipt=revised["receipt"],
                                           check_receipt=receipt,checks=checked)
        run_disposable_canaries(root,owner,case,receipt)
        cold=ApprovalOwner(root,workspace_identity="synthetic:assigned-project",session=uuid4().hex,clock=clock)
        history=cold("read_baseline_history",case)
        assert {entry["receipt"] for entry in history["versions"]}=={decision["receipt"],revised["receipt"]}
        with closing(DraftStore(draft_path)) as drafts:
            assert drafts.read(product,saved["draft"])=={**new,"body":{**body,"cases":[{**body["cases"][0],"outcome":word}]}}
    print("PRODUCTBRAIN_NATIVE_SYNTHETIC_PROPOSAL_REVIEWED_PACKET_BUILD_PASS",flush=True)


if __name__=="__main__":
    exercise(Path(sys.argv[1]).resolve(strict=True))
