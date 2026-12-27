"""Same authenticated ordinary owner entrant with source or installed engine."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import socket
import sqlite3
import stat
import time
from contextlib import closing
import subprocess
import sys
import tempfile
from unittest import TestCase, skipUnless
from uuid import uuid4

from engine.python.workspace_ipc import MAX_DESKTOP_FRAME, LocalPeerError, _read_frame, _send_frame

ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"

def disconnect_when_exact_job_open(process,pid,path,conn,request):
    """Observe real admitted job execution under a bounded, no-write reservation."""
    if type(pid) is not int or pid<=1:raise AssertionError("Invalid disposable owner pid.")
    def process_stat(number):
        value=(Path("/proc")/str(number)/"stat").read_text()
        fields=value[value.rfind(")")+2:].split()
        return int(fields[1]),fields[19]
    ancestor=pid
    for _ in range(4):
        if ancestor==process.pid:break
        if ancestor<=1:raise AssertionError("Disposable owner ancestry unavailable.")
        ancestor=process_stat(ancestor)[0]
    else:raise AssertionError("Disposable owner does not belong to launched process.")
    if (Path("/proc")/str(pid)).stat().st_uid!=os.geteuid():
        raise AssertionError("Disposable owner uid changed.")
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
            info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600):
        raise AssertionError("Exact private finding journal unavailable.")
    identity=(info.st_dev,info.st_ino)
    start=process_stat(pid)[1]
    pidfd=os.pidfd_open(pid)
    def opened():
        if process.poll() is not None or select.select([pidfd],[],[],0)[0] or process_stat(pid)[1]!=start:
            raise AssertionError("Disposable owner identity changed.")
        current=path.lstat()
        if (current.st_dev,current.st_ino)!=identity:
            raise AssertionError("Exact finding journal replaced.")
        for fd in (Path("/proc")/str(pid)/"fd").iterdir():
            try:actual=fd.stat()
            except FileNotFoundError:continue
            if (actual.st_dev,actual.st_ino)==identity:return True
        return False
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=1)) as reservation:
            reservation.execute("BEGIN IMMEDIATE")
            try:
                if opened():raise AssertionError("Owner already holds finding journal.")
                if (reservation.execute("SELECT state,fence FROM jobs").fetchall()!=[("pending",0)] or
                        reservation.execute("SELECT count(*) FROM results").fetchone()!=(0,)):
                    raise AssertionError("Finding not unstarted before controlled interruption.")
                deadline=time.monotonic()+1.5
                _send_frame(conn,request,MAX_DESKTOP_FRAME)
                while not opened():
                    if time.monotonic()>=deadline:raise AssertionError("Owner did not reach exact finding journal before timeout.")
                    time.sleep(.005)
                if time.monotonic()>=deadline:raise AssertionError("Execution observation exceeded bounded reservation.")
                # The transaction reservation still excludes
                # the actual owner's commit. Disconnect while
                # the live handler is executing, then release.
                conn.shutdown(socket.SHUT_RDWR)
            finally:
                reservation.rollback()
    finally:
        os.close(pidfd)



@contextmanager
def owner(workspace, runtime, *, require_clean_exit=False):
    installed=os.getenv("PB_APPROVAL_PACKAGED_ENGINE")
    command=([str(Path(installed).resolve(strict=True))] if installed else [sys.executable,str(ENTRY)])+["--workspace-owner"]
    process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        process.stdin.write(json.dumps({"workspace":str(workspace),"runtime":str(runtime)})+"\n")
        process.stdin.flush()
        ready,_,_=select.select([process.stdout],[],[],10)
        if not ready:
            raise AssertionError("The disposable packaged owner did not start.")
        status=json.loads(process.stdout.readline())
        if status["state"]!="owned":
            raise AssertionError("Could not exercise the disposable owner.")
        owner_record=json.loads((workspace/".productbrain.owner.json").read_text())
        key=owner_record["desktop_key"]
        def send(operation, value, *, authenticated=True, disconnect_after_send=False, disconnect_during_job_open=False):
            if disconnect_after_send or disconnect_during_job_open:assert authenticated and operation=="run_build_investigation"
            assert not (disconnect_after_send and disconnect_during_job_open)
            nonce=uuid4().hex
            request={"version":1,"workspace":status["workspace"],"incarnation":status["incarnation"],
                     "operation":operation,"nonce":nonce,"value":value}
            if authenticated:
                request["key"]=key
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.settimeout(5)
                conn.connect(status["endpoint"])
                if disconnect_during_job_open:
                    from engine.python.build_investigation_owner import FILE
                    # The fixture driver authenticates this already-owned
                    # disposable workspace; no other process/file is observed.
                    path=workspace/FILE
                    pid=owner_record["pid"]
                    disconnect_when_exact_job_open(process,pid,path,conn,request)
                    return None
                _send_frame(conn,request,MAX_DESKTOP_FRAME)
                if disconnect_after_send:
                    # Actual authenticated client goes away without reading
                    # any result. This is local transport loss, not a provider.
                    conn.shutdown(socket.SHUT_RDWR)
                    return None
                reply=_read_frame(conn,MAX_DESKTOP_FRAME)
            assert reply["operation"]==operation+"_result" and reply["nonce"]==nonce
            return reply["value"]
        yield send
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        if require_clean_exit and process.returncode!=0:
            raise AssertionError("The disposable owner did not terminate cleanly.")


@skipUnless(sys.platform=="linux","Linux workspace owner transport")
class InstalledOwnerApproval(TestCase):
    def test_ordinary_approval_owner_only_and_restart(self):
        with tempfile.TemporaryDirectory(prefix="pba-") as temp:
            root=Path(temp)
            workspace,runtime=root/"workspace",root/"run"
            workspace.mkdir(mode=0o700); runtime.mkdir(mode=0o700)
            generation=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
            outcome="Guest comments without a paid editor seat."
            with owner(workspace,runtime) as send:
                original=send("read_draft",None)["record"]
                case={"id":original["body"]["active_case"],"name":"Next invitation",
                      "condition":"Guest invited after this decision.","outcome":outcome}
                draft=send("save_draft",{"revision":0,"body":{**original["body"],"cases":[case]}})
                from base64 import b64encode
                source=send("add_evidence",{"caption":"Invitations.md","bytes":
                    b64encode(b"Earlier guests stay protected.\r\nNo new paid seat.\r\n").decode("ascii"),"replaces":None})
                ref=source["reference"]
                scope={"product":original["product"],"case_id":case["id"]}
                data={**scope,"draft":draft["draft"],"draft_revision":draft["revision"],"draft_receipt":draft["receipt"],
                      "locators":[{"reference":ref,"start_line":2,"end_line":2}],
                      "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":outcome,
                        "protections":{"state":"recorded","items":["Earlier guests stay protected."]},
                        "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                        "effective_from":generation,"effective_end":{"state":"open"}}}
                with self.assertRaises((LocalPeerError, ConnectionError)):
                    send("prepare_baseline",data,authenticated=False)
                prepared=send("prepare_baseline",data)
                self.assertEqual(prepared["state"],"review_required")
                self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
                attempt=uuid4().hex
                confirmation={**data,"choice":"approve_selected","attempt":attempt,"review_digest":prepared["review_digest"]}
                with self.assertRaises((LocalPeerError, ConnectionError)):
                    send("approve_baseline",confirmation,authenticated=False)
                self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
                recorded=send("approve_baseline",confirmation)
                self.assertEqual(recorded["state"],"recorded")
                packet_request={**scope,"baseline_receipt":recorded["receipt"],"baseline_version":recorded["version"],
                                "citation":data["locators"][0],"check_receipt":None}
                ready=send("preview_implementation_packet",packet_request)
                paste={"packet":packet_request,"packet_digest":ready["packet_digest"]}
                stage={"selection":paste,"submission":{"choice":"stage_pasted_wording","outcome":"Guest can view"}}
                with self.assertRaises((LocalPeerError, ConnectionError)):
                    send("stage_pasted_proposal",stage,authenticated=False)
                self.assertFalse((workspace/"owner-pasted-proposals-v1.sqlite3").exists())
                pending=send("stage_pasted_proposal",stage)
                self.assertEqual(pending["origin"],"owner-pasted-unverified")
                self.assertEqual(send("stage_pasted_proposal",stage),pending)
                self.assertEqual(send("read_draft",None)["record"]["receipt"],draft["receipt"])
            with owner(workspace,runtime) as reopened:
                recovered=reopened("recover_baseline_receipt",{**scope,"attempt":attempt})
                self.assertEqual(recovered,recorded)
                active=reopened("read_baseline",{**scope,"recorded_at":recorded["recorded_at"],"effective_at":generation})
                self.assertEqual(active["receipt"],recorded["receipt"])
                self.assertEqual(active["selection"]["metadata"]["outcome"],outcome)
                self.assertEqual(active["selection"]["basis"]["pins"][0]["reference"],ref)
                self.assertEqual(reopened("prepare_baseline",data),recorded)
                compared=reopened("review_pasted_proposal",{"selection":paste})
                self.assertEqual(compared["state"],"draft-review-required")
                self.assertEqual(compared["comparison"]["proposal"],{"status":"not-approved","outcome":"Guest can view"})
                adoption={"selection":paste,"choice":{"choice":"use_proposal_in_draft",
                                                       "review_digest":compared["review_digest"]}}
                with self.assertRaises((LocalPeerError, ConnectionError)):
                    reopened("adopt_pasted_proposal",adoption,authenticated=False)
                self.assertEqual(reopened("read_draft",None)["record"]["receipt"],draft["receipt"])
                result=reopened("adopt_pasted_proposal",adoption)
                self.assertEqual(result["state"],"saved-to-draft")
                new=result["draft"]
                self.assertEqual(reopened("adopt_pasted_proposal",adoption),{"state":"unavailable"})
                query={**{k:new[k] for k in ("product","draft","revision","receipt")},"case_id":case["id"]}
                with self.assertRaises((LocalPeerError, ConnectionError)):
                    reopened("read_local_product_diff",query,authenticated=False)
                diff=reopened("read_local_product_diff",query)
                self.assertEqual(diff["outcomes"][0]["status"],"outcome_changed")
                self.assertEqual(diff["accepted"]["receipt"],recorded["receipt"])
                self.assertEqual(reopened("read_local_product_diff",{**query,"case_id":"0"*32}), {"state":"unavailable"})

    def test_ordinary_correction_deferral_requires_authenticated_owner(self):
        from base64 import b64encode
        with tempfile.TemporaryDirectory(prefix="pbd-") as temp:
            workspace,runtime=Path(temp)/"workspace",Path(temp)/"run"
            workspace.mkdir(mode=0o700);runtime.mkdir(mode=0o700)
            with owner(workspace,runtime) as send:
                original=send("read_draft",None)["record"]
                case={"id":original["body"]["active_case"],"name":"Next invitation",
                      "condition":"Next guest invite.","outcome":"Guest comments without a paid seat."}
                draft=send("save_draft",{"revision":0,"body":{**original["body"],"cases":[case]}})
                source=send("add_evidence",{"caption":"Invitations.md","bytes":b64encode(b"No new paid seat.\n").decode("ascii"),"replaces":None})
                data={"product":original["product"],"case_id":case["id"],"draft":draft["draft"],
                      "draft_revision":draft["revision"],"draft_receipt":draft["receipt"],
                      "locators":[{"reference":source["reference"],"start_line":1,"end_line":1}],
                      "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                      "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                      "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                      "effective_from":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),"effective_end":{"state":"open"}}}
                prepare=send("prepare_baseline",data)
                approved=send("approve_baseline",{**data,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":prepare["review_digest"]})
                self.assertEqual(approved["state"],"recorded")
                send("add_evidence",{"caption":"Invitations.md","bytes":b64encode(b"Correction.\n").decode("ascii"),"replaces":source["reference"]})
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("read_current_correction_deferral",None,authenticated=False)
                view=send("read_current_correction_deferral",None)
                self.assertEqual(view["correction"],"linked_source_correction")
                path=workspace/"correction-attention-v1.sqlite3"
                self.assertFalse(path.exists())
                command={"choice":"defer","event":view["event"],"pin":view["pin"],"attempt":uuid4().hex,"until":None}
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("defer_current_correction",command,authenticated=False)
                self.assertFalse(path.exists())
                proof={p:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                record=send("defer_current_correction",command)
                self.assertEqual(record["state"],"recorded")
                self.assertEqual(send("defer_current_correction",command),record)
                self.assertEqual({p:p.read_bytes() for p in proof},proof)
            with owner(workspace,runtime) as reopened:
                self.assertTrue(reopened("read_current_correction_deferral",None)["deferred"])
                self.assertEqual(reopened("read_attention",None)["current_decision"],"review_needed")
                self.assertEqual({p:p.read_bytes() for p in proof},proof)

    def test_product_statement_only_authenticated_desktop_owner(self):
        from base64 import b64encode
        with tempfile.TemporaryDirectory(prefix="pbs-") as temp:
            workspace,runtime=Path(temp)/"workspace",Path(temp)/"run"
            workspace.mkdir(mode=0o700);runtime.mkdir(mode=0o700)
            with owner(workspace,runtime) as send:
                product=send("read_draft",None)["record"]["product"]
                raw=b"Goal: reduce decision review time.\r\n"
                ref=send("add_evidence",{"caption":"Intent.md","bytes":b64encode(raw).decode(),"replaces":None})["reference"]
                scope={"product":product}
                source=send("list_product_statement_sources",scope)["rows"][0]
                self.assertEqual(source["reference"],ref)
                request={**scope,"category":"goal","operation":"approve","previous":None,"reason":"Owner reviewed wording.",
                         "effective_from":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                         "locator":{"reference":ref,"source_id":source["source_id"],"start_line":1,"end_line":1}}
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("prepare_product_statement",request,authenticated=False)
                review=send("prepare_product_statement",request)
                self.assertEqual(review["state"],"review_required")
                self.assertEqual(review["decision"]["citation"]["quote"].encode(),raw)
                command={**scope,"category":"goal","review_digest":review["review_digest"],"attempt":uuid4().hex,
                         "choice":"confirm_reviewed_product_statement"}
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("confirm_product_statement",command,authenticated=False)
                self.assertFalse((workspace/"product-statements-v1.sqlite3").exists())
                self.assertEqual(send("decline_product_statement",{**scope,"category":"goal","review_digest":review["review_digest"]}),{"state":"declined"})
                self.assertEqual(send("confirm_product_statement",command),{"state":"unavailable"})
                review=send("prepare_product_statement",request)
                command={**command,"review_digest":review["review_digest"]}
                receipt=send("confirm_product_statement",command)
                self.assertEqual(receipt["state"],"recorded")
                self.assertEqual(send("confirm_product_statement",command),receipt)
                current=send("read_product_statements",scope)
                self.assertEqual(current["goal"]["measured_outcome"],"not_checked")
                self.assertEqual(current["goal"]["receipt"],receipt["receipt"])
                self.assertEqual(current["purpose"],{"state":"unknown"})
                self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
            with owner(workspace,runtime) as reopened:
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    reopened("read_product_statements",scope,authenticated=False)
                self.assertEqual(reopened("read_product_statements",scope),current)
