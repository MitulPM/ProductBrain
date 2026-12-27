"""Guest-only source fixture. Never invoke on the runner or a physical host."""
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import resource
import sqlite3
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing

# The verified payload inventory must remain exact across later optional probes.
# Set only on the isolated guest entry, not when importing source tests.
if __name__ == "__main__":
    sys.dont_write_bytecode = True

SERIAL = "ProductBrain-B1-Suspend-Guest ds=nocloud"
A, B = "guest-commit-a", "guest-expire-b"
INPUT = {"case":"Guest comments","evidence":"fixture#text"}
EFFECT = {"result":"Existing editors retain access"}
BUS = "org.freedesktop.login1"
OBJ = "/org/freedesktop/login1"
IFACE = BUS+".Manager"
SOURCE_STAGES=("imports_done","policy_wait","policy_half","policy_ready","selected_source_begin",
               "selected_source_ready","worker_spawn","worker_ready","sleep_cycle_enter")
SLEEP_PHASES=("calibration","fixture","combined")
SLEEP_STAGES=("preparing_true","preparing_false","preparing_unknown","can_yes","can_no","can_challenge","can_na","can_unknown",
              "inhibitor","subscribed","request_sent","reply","signal_sleep","before_ok","inhibitor_closed",
              "signal_wake","after_ok","callback_failed","request_failed","timeout",
              "error_no_reply","error_access_denied","error_in_progress","error_not_supported","error_other")


def source_diagnostic(stage):
    require(stage in SOURCE_STAGES,"unexpected source diagnostic")
    diagnostic("SOURCE_FIXTURE_STAGE_"+stage.upper())


def sleep_diagnostic(phase,stage):
    require(phase in SLEEP_PHASES and stage in SLEEP_STAGES,"unexpected cycle diagnostic")
    diagnostic("CYCLE_"+phase.upper()+"_"+stage.upper())


def sleep_error(error):
    try:name=error.get_dbus_name()
    except Exception:return "error_other"
    return {"org.freedesktop.DBus.Error.NoReply":"error_no_reply",
            "org.freedesktop.DBus.Error.AccessDenied":"error_access_denied",
            "org.freedesktop.login1.OperationInProgress":"error_in_progress",
            "org.freedesktop.login1.SleepVerbNotSupported":"error_not_supported",
            "org.freedesktop.DBus.Error.NotSupported":"error_not_supported"}.get(name,"error_other")


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def text(path):
    return Path(path).read_text().strip()


def diagnostic(stage):
    # Fixed stage names only; stdout is the separate diagnostic COM1.
    print("PB_B1_BOOT "+stage,flush=True)


def verify_payload(root, expected):
    """Authenticate the bounded exact NoCloud tracked source before imports."""
    require(re.fullmatch(r"[0-9a-f]{64}",expected) is not None,"invalid guest source digest")
    root=root.resolve(strict=True)
    def bounded_file(name,limit):
        path=root/name
        info=path.lstat()
        require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode) and info.st_nlink==1
                and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o644 and 0<info.st_size<=limit,
                "guest source file unavailable")
        with path.open("rb") as file:raw=file.read(limit+1)
        require(len(raw)==info.st_size,"guest source changed")
        return raw
    raw=bounded_file("manifest.json",65536)
    require(hashlib.sha256(raw).hexdigest()==expected,"guest source manifest mismatch")
    entries=json.loads(raw)
    require(type(entries) is list and 0<len(entries)<250,"guest source inventory unavailable")
    names=set();total=0
    for row in entries:
        require(type(row) is list and len(row)==2 and all(type(x) is str for x in row),"invalid guest source entry")
        name,digest=row
        require((name in {"guest.py","broker_dispatch_control.py","packaged_guest.py","tracefs_calibration.py","broker_fd_causality.py","broker_deferred_control.py","ordinary_packaged_guest.py","tests/test_observed_guest_billing.py","native_logind_guest.py","native_logind_transport.py","protected_stock_actuator.py","protected_recipient_service.py","protected_recipient_root.py","protected_recipient_isolation.py","protected_recipient_terminal.py","protected_startup_media_guest.py"} or re.fullmatch(r"engine/python/[A-Za-z0-9_/.-]+\.py",name)) and
                all(part not in ("", ".", "..") for part in name.split("/")) and name not in names and
                re.fullmatch(r"[0-9a-f]{64}",digest),"invalid guest source path")
        names.add(name)
        data=bounded_file(name,3*1024*1024-total);total+=len(data)
        require(hashlib.sha256(data).hexdigest()==digest,"guest source bytes mismatch")
    require("guest.py" in names and "engine/python/local_jobs.py" in names,"required guest source unavailable")
    actual=set()
    for i,path in enumerate(root.rglob("*")):
        require(i<512 and not path.is_symlink(),"guest source inventory unavailable")
        info=path.lstat()
        require(info.st_uid==os.geteuid() and not stat.S_IMODE(info.st_mode)&0o022,"guest source ownership unavailable")
        if stat.S_ISREG(info.st_mode):actual.add(str(path.relative_to(root)))
        else:require(stat.S_ISDIR(info.st_mode),"unexpected guest source entry")
    require(actual==names|{"manifest.json"},"unexpected guest source inventory")


def guest_guard(source_hash):
    # This is additionally only delivered by the reviewed NoCloud seed. The
    # fixed SMBIOS identity and no-NIC check prevent any host suspend fallback.
    require(os.geteuid()==0, "guest controller root required")
    diagnostic("ROOT_OK")
    require(text("/sys/class/dmi/id/product_serial")==SERIAL, "not designated guest")
    diagnostic("DMI_OK")
    require({p.name for p in Path("/sys/class/net").iterdir()}=={"lo"}, "guest NIC present")
    diagnostic("NO_NIC_OK")
    require(Path("/run/pb-suspend-preview/guest.py").resolve()==Path(__file__).resolve(), "wrong guest source")
    require(subprocess.run(["systemd-detect-virt","--vm"],capture_output=True,text=True,timeout=5).stdout.strip()=="qemu",
            "not TCG QEMU guest")
    diagnostic("QEMU_OK")
    require(subprocess.run(["systemctl","show","-p","ActiveState","--value","cloud-config.service"],
                           capture_output=True,text=True,check=True,timeout=5).stdout.strip()=="active",
            "guest config stage incomplete")
    verify_payload(Path("/run/pb-suspend-preview"),source_hash)
    diagnostic("PAYLOAD_VERIFIED")
    require("mem" in text("/sys/power/state").split() and "deep" in text("/sys/power/mem_sleep").replace("[","").replace("]","").split(),"S3 unsupported")
    diagnostic("S3_SUPPORTED")
    require("[none]" in text("/sys/power/pm_test"),"kernel PM test mode")
    diagnostic("PM_TEST_OK")
    require(Path("/sys/power/suspend_stats/success").is_file(),"no kernel success counter")
    diagnostic("STATS_OK")
    # Guest only, after guard; never writes host sysfs.
    Path("/sys/power/mem_sleep").write_text("deep\n")
    require("[deep]" in text("/sys/power/mem_sleep"),"deep mode not selected")
    diagnostic("DEEP_SELECTED")


def clock_pair():
    return (time.clock_gettime_ns(time.CLOCK_BOOTTIME), time.monotonic_ns(), time.time_ns())


def identity(pid):
    # Linux /proc starttime, independent of PID reuse.
    tail = text(f"/proc/{pid}/stat").rsplit(")",1)[1].split()
    return (pid,int(tail[19]))


def emit(phase, data):
    wire=json.dumps({"phase":phase,**data},sort_keys=True,separators=(",",":"))
    require(len(wire)<1000,"guest record too large")
    data=("PB_GUEST_SUSPEND "+wire+"\n").encode("ascii")
    try:
        port=os.open("/dev/ttyS1",os.O_WRONLY|os.O_NOCTTY|os.O_NONBLOCK)
        try:require(os.write(port,data)==len(data),"partial serial record")
        finally:os.close(port)
        diagnostic("COM2_WRITE_OK")
    except BaseException:
        diagnostic("COM2_WRITE_FAILED")
        raise


def kernel_pair():
    output=subprocess.run(["journalctl","-k","-b","-n","1000","-o","cat","--no-pager"],
                          capture_output=True,text=True,check=True,timeout=5).stdout
    require(len(output)<=1024*1024,"kernel journal cap")
    return (sum(line=="PM: suspend entry (deep)" for line in output.splitlines()),
            sum(line=="PM: suspend exit" for line in output.splitlines()))


def sleep_cycle(phase, minimum_ms, before=lambda:None, after=lambda:None,packaged=None,ordinary_requested=False,ordinary_ready=None,ordinary=None):
    # Stock guest logind signals; absence of dbus/GI is an explicit hold.
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    diagnostic("DBUS_IMPORT_OK")
    DBusGMainLoop(set_as_default=True)
    bus=dbus.SystemBus()
    peer=str(bus.get_name_owner(BUS))
    diagnostic("LOGIND_OK")
    obj=bus.get_object(peer,OBJ,introspect=False)
    manager=dbus.Interface(obj,IFACE)
    # Observations only; unavailable does not invent a state or change proof.
    try:
        value=dbus.Interface(obj,"org.freedesktop.DBus.Properties").Get(IFACE,"PreparingForSleep",timeout=5)
        sleep_diagnostic(phase,"preparing_true" if value is True or type(value) is dbus.Boolean and bool(value) else
                         "preparing_false" if value is False or type(value) is dbus.Boolean else "preparing_unknown")
    except Exception:sleep_diagnostic(phase,"preparing_unknown")
    try:
        value=str(manager.CanSuspend(timeout=5))
        sleep_diagnostic(phase,"can_"+value if value in ("yes","no","challenge","na") else "can_unknown")
    except Exception:sleep_diagnostic(phase,"can_unknown")
    lock=manager.Inhibit("sleep","ProductBrain guest fixture","Commit and policy boundary","delay").take()
    diagnostic("INHIBITOR_OK");sleep_diagnostic(phase,"inhibitor")
    phases=[]; failures=[]; loop=GLib.MainLoop()
    boot=text("/proc/sys/kernel/random/boot_id"); instance=identity(os.getpid())
    successes=int(text("/sys/power/suspend_stats/success"));entries,exits=kernel_pair()
    times=clock_pair()
    cycle_id=hashlib.sha256(json.dumps([boot,instance,times[1]],separators=(",",":")).encode("ascii")).hexdigest()
    def close_lock():
        nonlocal lock
        if lock is not None:
            os.close(lock);lock=None
    def signal(value, sender=None):
        try:
            require(sender==peer and type(value) is dbus.Boolean,"untrusted sleep signal")
            state=bool(value)
            require(phases==([] if state else [True]),"unexpected sleep signal order")
            phases.append(state)
            if state:
                sleep_diagnostic(phase,"signal_sleep")
                before();sleep_diagnostic(phase,"before_ok")
                close_lock();sleep_diagnostic(phase,"inhibitor_closed")
            else:
                sleep_diagnostic(phase,"signal_wake")
                after();sleep_diagnostic(phase,"after_ok")
                loop.quit()
        except Exception:
            sleep_diagnostic(phase,"callback_failed")
            failures.append(True);close_lock();loop.quit()
    match=bus.add_signal_receiver(signal,signal_name="PrepareForSleep",dbus_interface=IFACE,
        bus_name=peer,path=OBJ,sender_keyword="sender")
    diagnostic("SUBSCRIBED");sleep_diagnostic(phase,"subscribed")
    def error(exc):
        sleep_diagnostic(phase,sleep_error(exc))
        failures.append(True);loop.quit()
    def timed_out():
        sleep_diagnostic(phase,"timeout")
        failures.append(True);loop.quit();return False
    timeout=GLib.timeout_add_seconds(35,timed_out)
    try:
        require(phase=="combined","expected one combined real S3 cycle")
        ready={"cycle_id":cycle_id,"sleep_signal_subscribed":True,"delay_inhibitor":True}
        emit("calibration_ready",ready);emit("fixture_ready",ready)
        if packaged is not None:
            require(packaged.ready is not None and time.time_ns()//1_000_000<packaged.ready["expires"],"packaged lease expired before S3")
            emit("packaged_ready",{"cycle_id":cycle_id,"manifest_sha256":packaged.expected,"engine_sha256":packaged.evidence["engine_sha256"]})
            if ordinary_requested:
                bound={"cycle_id":cycle_id,"manifest_sha256":packaged.expected,"engine_sha256":packaged.evidence["engine_sha256"]}
                if ordinary_ready is None or ordinary is None or not ordinary.check_pre_sleep():emit("ordinary_ready_held",bound)
                else:emit("ordinary_ready",{**bound,**ordinary_ready})
        try:
            manager.Suspend(dbus.Boolean(False),reply_handler=lambda:sleep_diagnostic(phase,"reply"),error_handler=error,timeout=25)
            sleep_diagnostic(phase,"request_sent")
        except Exception:
            sleep_diagnostic(phase,"request_failed");raise
        loop.run()
        require(not failures and phases==[True,False],"missing authenticated sleep/wake signals")
        require(str(bus.get_name_owner(BUS))==peer,"logind incarnation changed")
        require(identity(os.getpid())==instance and text("/proc/sys/kernel/random/boot_id")==boot,"guest rebooted")
        require(int(text("/sys/power/suspend_stats/success"))==successes+1,"kernel suspend not successful exactly once")
        journal_deadline=time.monotonic()+5
        while kernel_pair()!=(entries+1,exits+1) and time.monotonic()<journal_deadline:time.sleep(.1)
        require(kernel_pair()==(entries+1,exits+1),"kernel PM entry/exit not observed")
        end=clock_pair()
        slept=(end[0]-times[0]-(end[1]-times[1]))//1_000_000
        require(minimum_ms<=slept<=120_000,"actual suspend clock delta unavailable")
        require(end[2]>times[2],"guest wall clock did not advance")
        return {"cycle_id":cycle_id,"suspend_ms":slept,"kernel_success_delta":1,"same_boot_process":True,
                "logind_signal_pair":True,"kernel_pm_pair":True,"delay_released_before_sleep":lock is None}
    finally:
        close_lock();match.remove()
        # Timeout callback can already have removed itself.
        if not failures:GLib.source_remove(timeout)


def reject(fn, error):
    try:fn()
    except error:return True
    return False


def old_worker(db, pipe, ack):
    from engine.python.local_jobs import LocalJobs, JobUnavailable
    with closing(sqlite3.connect(db,isolation_level=None)) as cx:
        jobs=LocalJobs(cx)
        jobs.enqueue(A,INPUT);jobs.enqueue(B,INPUT)
        first=jobs.claim(A,15000);require(first is not None,"old A claim")
        receipt=jobs.complete(first,EFFECT)
        second=jobs.claim(B,15000);require(second is not None,"old B claim")
        # Controller barrier is not client acknowledgement; receipt remains
        # withheld in live worker memory on an independent pipe.
        pipe.send((first.expires,second.expires,second.fence))
        require(pipe.recv()=="reject","old worker protocol")
        require(reject(lambda:jobs.complete(first,EFFECT),JobUnavailable),"A duplicate")
        require(reject(lambda:jobs.complete(second,EFFECT),JobUnavailable),"expired B complete")
        require(reject(lambda:jobs.retry(second),JobUnavailable),"expired B retry")
        pipe.send(True)
        require(pipe.recv()=="fenced","old worker protocol")
        require(reject(lambda:jobs.complete(second,EFFECT),JobUnavailable),"old B after new fence")
        pipe.send(True)
        require(pipe.recv()=="ack","old worker protocol")
        ack.send(receipt)


def fresh_worker(db, pipe):
    from engine.python.local_jobs import LocalJobs
    with closing(sqlite3.connect(db,isolation_level=None)) as cx:
        jobs=LocalJobs(cx);lease=jobs.claim(B,15000)
        require(lease is not None,"new B claim")
        pipe.send(lease.fence)
        require(pipe.recv()=="complete","new worker protocol")
        jobs.complete(lease,EFFECT)
        pipe.send(True)


def read_pipe(pipe):
    require(pipe.poll(10),"worker barrier timeout")
    return pipe.recv()


def snapshot(db):
    with closing(sqlite3.connect(Path(db).as_uri()+"?mode=ro",uri=True)) as cx:
        return (cx.execute("SELECT id,state,fence,expires,digest FROM jobs ORDER BY id").fetchall(),
                cx.execute("SELECT job,input_digest,result,receipt FROM results ORDER BY job").fetchall())


def receipt_valid(row):
    job,digest,result,receipt=row
    return json.loads(result)==EFFECT and receipt==hashlib.sha256((job+":"+digest+":"+result).encode("ascii")).hexdigest()


def selected_source(root):
    from engine.python.discovery_api import Discovery
    from engine.python.draft_api import action
    workspace=root/"workspace";workspace.mkdir(mode=0o700)
    selection=root/"selected";selection.mkdir(mode=0o700)
    source=selection/"policy.md";source.write_bytes(b"Original disposable policy.\r\n")
    action(workspace,"read_draft",None)
    owner=Discovery(workspace)
    folder=owner("discover_preview",{"path":str(selection)})["selection"]
    staged=owner("discover_step",{"selection":folder})["files"][0]["staged"]
    request={"selection":folder,"staged":staged}
    owner("inspect_staged_source",{**request,"start_line":None,"end_line":None})
    kept=owner("retain_staged_source",{**request,"choice":"keep_as_evidence"})
    require(kept.get("state")=="retained_evidence","source retain failed")
    key={"selection":owner("read_local_connector",{})["selection"]}
    active=owner("authorize_local_connector",{**key,"choice":"watch_one_local_source","duration_seconds":60})
    require(active.get("state")=="active" and active.get("fetch_attempts")==0,"source grant failed")
    source.write_bytes(b"Changed disposable source.\r\n")
    queued=owner("queue_local_connector",key)
    require(queued.get("state")=="queued" and queued.get("fetch_attempts")==0,"source queue failed")
    return owner,key,workspace


def run_fixture(packaged=None,ordinary=None,ordinary_requested=False):
    from engine.python.local_jobs import LocalJobs
    from engine.python.background_policy import BackgroundPolicy,INTERVAL_MS
    from unittest.mock import patch
    context=mp.get_context("spawn")
    if packaged is None:source_diagnostic("imports_done")
    policy=BackgroundPolicy();require(policy.status()["scope"] is None,"background default not off")
    now=lambda:time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1_000_000
    scope="Local fixture";grant={"token":"initial","expires":0};reads=[]
    def resolve(s):
        return grant["token"] if s==scope and now()<grant["expires"] else None
    policy.opt_in(scope,now())
    # Begin the actual BOOTTIME interval before independent controller
    # startup. Initial grant still expires at zero: no check, content read,
    # lease or agent work can run during this overlap. The original full
    # interval remains the sole gate before fresh grant/check preparation.
    deadline=policy.status()["next"]
    if packaged is not None:
        diagnostic("PACKAGED_FIXTURE_STAGE_POLICY_INTERVAL_STARTED")
        diagnostic("PACKAGED_FIXTURE_STAGE_START");packaged.start(diagnostic);diagnostic("PACKAGED_FIXTURE_STAGE_INITIALIZED")
    if ordinary is not None:
        try:ordinary.start()
        except Exception:
            ordinary.close();ordinary=None
    # Real policy interval; no injected clock or shortening.
    if packaged is not None:diagnostic("PACKAGED_FIXTURE_STAGE_POLICY_WAIT")
    if packaged is None:source_diagnostic("policy_wait")
    half=False;awake_limit=time.monotonic()+75
    while now()<deadline:
        if packaged is None:require(time.monotonic()<awake_limit,"policy wait did not advance")
        if not half and deadline-now()<=30_000:
            if packaged is None:source_diagnostic("policy_half")
            else:diagnostic("PACKAGED_FIXTURE_STAGE_POLICY_HALF")
            half=True
        time.sleep(max(0,min(1,(deadline-now())/1000)))
    if packaged is None:source_diagnostic("policy_ready")
    if packaged is not None:diagnostic("PACKAGED_FIXTURE_STAGE_POLICY_READY")
    if ordinary is not None:
        try:ordinary.initialize()
        except Exception:
            ordinary.close();ordinary=None
    grant["expires"]=now()+60_000
    check=policy.prepare(now(),resolve);require(check is not None,"pre-sleep local check missing")
    with tempfile.TemporaryDirectory(prefix="pb-guest-work-") as tmp:
        root=Path(tmp)
        db=str(root/"jobs.sqlite3")
        if packaged is None:source_diagnostic("selected_source_begin")
        owner,key,workspace=selected_source(root)
        if packaged is None:source_diagnostic("selected_source_ready")
        if packaged is not None:diagnostic("PACKAGED_FIXTURE_STAGE_SOURCE_READY")
        journal=lambda:{p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
        protected=journal()
        parent,child=context.Pipe()
        ack,parent_ack=context.Pipe(duplex=False)
        ordinary_ready=None
        if packaged is not None:
            diagnostic("PACKAGED_FIXTURE_STAGE_PREPARE");packaged.prepare(diagnostic);diagnostic("PACKAGED_FIXTURE_STAGE_PREPARED")
        old=context.Process(target=old_worker,args=(db,child,parent_ack))
        old.start();child.close();parent_ack.close()
        if packaged is None:source_diagnostic("worker_spawn")
        fresh=None
        try:
            expires_a,expires_b,old_fence=read_pipe(parent)
            if packaged is None:source_diagnostic("worker_ready")
            if packaged is not None:diagnostic("PACKAGED_FIXTURE_STAGE_WORKER_READY")
            worker=identity(old.pid)
            rows,results=snapshot(db)
            require(len(rows)==2 and rows[0][:2]==(A,"done") and rows[1][:2]==(B,"leased"),
                    "commit/lease barrier")
            require(len(results)==1 and results[0][0]==A and receipt_valid(results[0]) and not ack.poll(),"commit before client ack")
            # Only after base/source readiness, hold the ordinary A reply and
            # B lease. No artificial lease extension or clock adjustment.
            if ordinary is not None:
                try:ordinary_ready=ordinary.prepare()
                except Exception:
                    ordinary.close();ordinary=None
            require(time.time_ns()//1_000_000<min(expires_a,expires_b),"lease expired before sleep")
            def before():
                if ordinary_requested:
                    require(time.time_ns()//1_000_000<min(expires_a,expires_b,packaged.ready["expires"]),
                            "base lease expired before authenticated sleep")
                if ordinary is not None:ordinary.check_pre_sleep(authenticated=True)
                policy.transition("sleep")
                require(policy.status()["paused"] and not policy.dispatch(check,now(),resolve,reads.append) and not reads,"sleep did not suppress old work")
            def after():policy.transition("wake")
            if packaged is None:source_diagnostic("sleep_cycle_enter")
            proof=sleep_cycle("combined",60_000,before,after,packaged,ordinary_requested,ordinary_ready,ordinary)
            # Same actual QMP/logind/kernel cycle, separate stock proof before
            # any fixture post-resume predicates. No second control is implied.
            emit("calibration_pass",proof)
            if ordinary is not None:
                try:ordinary.release()
                except Exception:
                    ordinary.close();ordinary=None
            require(identity(old.pid)==worker and time.time_ns()//1_000_000>=max(expires_a,expires_b),"former worker or expiry not preserved")
            require(not ack.poll() and snapshot(db)==(rows,results),"effect/ack changed during suspend")
            require(policy.status()["paused"] and not policy.dispatch(check,now(),resolve,reads.append)
                and policy.prepare(now(),resolve) is None and not reads,"overdue work rechecked incorrectly")
            watch=owner._watch
            with patch.object(watch,"_metadata_stamp",side_effect=AssertionError("expired metadata")),patch.object(watch,"_read",side_effect=AssertionError("expired content")):
                expired=owner("read_local_connector",{})
                require(expired.get("state")=="expired" and expired.get("fetch_attempts")==0,"real selected grant not expired")
                require(owner("run_local_connector",key).get("state")=="expired","expired Run admitted")
            require(journal()==protected,"expired source altered authority")
            # Deliberate renewed local-only fixture token; no provider or automatic transfer.
            grant.update(token="fresh",expires=now()+60_000)
            fresh_check=policy.prepare(now(),resolve)
            require(fresh_check is not None and policy.dispatch(fresh_check,now(),resolve,reads.append),"fresh local recheck failed")
            require(reads==[scope] and policy.prepare(now(),resolve) is None,"duplicate overdue work")
            parent.send("reject");require(read_pipe(parent) is True,"old lease refusal")
            require(snapshot(db)==(rows,results),"expired worker changed effect")
            next_parent,next_child=context.Pipe()
            fresh=context.Process(target=fresh_worker,args=(db,next_child));fresh.start();next_child.close()
            require(read_pipe(next_parent)>old_fence,"new fence not advanced")
            parent.send("fenced");require(read_pipe(parent) is True,"former worker accepted after new fence")
            next_parent.send("complete");require(read_pipe(next_parent) is True,"fresh completion")
            fresh.join(10);require(fresh.exitcode==0,"fresh worker exit")
            with closing(sqlite3.connect(db,isolation_level=None)) as cx:
                cold=LocalJobs(cx)
                first=cold.recover(A);second=cold.recover(B)
                require(first==cold.recover(A) and second==cold.recover(B) and cold.claim(A) is None and cold.claim(B) is None,"cold replay")
            done,exact=snapshot(db)
            require(len(exact)==2 and exact[0]==results[0] and all(receipt_valid(row) for row in exact),"one local effect per job")
            parent.send("ack");require(read_pipe(ack)==first["receipt"],"delayed original acknowledgment changed")
            old.join(10);require(old.exitcode==0,"old worker exit")
            proof.update(commit_before_ack=True,old_worker_same=True,expired_worker_denied=True,
                fresh_fence=True,one_effect_per_job=True,exact_cold_replay=True,
                sleep_policy_paused=True,overdue_policy_rechecked=True,one_fresh_local_check=True,
                expired_selected_grant_no_fetch=True,journals_unchanged=True)
            emit("fixture_pass",proof)
            if packaged is not None:
                result=packaged.resume(diagnostic)
                emit("packaged_pass",{"cycle_id":proof["cycle_id"],"manifest_sha256":packaged.expected,"engine_sha256":packaged.evidence["engine_sha256"],**result})
                if ordinary_requested:
                    bound={"cycle_id":proof["cycle_id"],"manifest_sha256":packaged.expected,"engine_sha256":packaged.evidence["engine_sha256"]}
                    if ordinary is not None:
                        try:observed=ordinary.collect()
                        except Exception:observed=None
                        ordinary.close();ordinary=None
                    else:observed=None
                    if observed is not None:emit("ordinary_pass",{**bound,**observed})
                    else:emit("ordinary_held",bound)
        finally:
            for worker in (old,fresh):
                if worker is not None and worker.is_alive():
                    worker.terminate();worker.join(3)
    return proof["cycle_id"]


def broker_result_projection(result, stages, service_stages):
    """Fixed optional diagnostics only. No raw child content is returned."""
    expected={"state":"synthetic_dispatch_controls_observed","control_calls":2,
              "control_replies":2,"fd_adoptions":2,"service_pidfd_terminal":True,
              "omission_refused":True,"incarnation_mismatch_refused":True,
              "whole_broker_loss_accounted":False,"delegated_kernel_observed":False,
              "qualifies_product":False}
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ValueError("duplicate optional field")
            value[key]=item
        return value
    if not result.stdout:return ("wrapper_empty","none")
    if len(result.stdout)>1024:return ("wrapper_oversized","none")
    try:observed=json.loads(result.stdout,object_pairs_hook=unique)
    except (ValueError,UnicodeError):return ("wrapper_malformed","none")
    # Controller returns valid held JSON with exit0 on a normal held result.
    # Preserve that exact fixed diagnostic regardless of exit status.
    if (type(observed) is dict and set(observed)=={"state","stage","service_stage"}
            and observed["state"]=="held" and type(observed["stage"]) is str
            and type(observed["service_stage"]) is str and observed["stage"] in stages
            and observed["service_stage"] in service_stages):
        return (observed["stage"],observed["service_stage"])
    if result.returncode!=0:return ("wrapper_nonzero","none")
    if type(observed) is dict and observed==expected and all(type(observed[k]) is type(v) for k,v in expected.items()):
        return None
    return ("wrapper_malformed","none")


def optional_broker_control():
    # Only a manifest-verified optional payload, after strict fixture_complete.
    # No raw child output on COM1/COM2 and no effect on the S3 result.
    script=Path("/run/pb-suspend-preview/broker_dispatch_control.py")
    if not script.is_file():return
    try:
        from broker_dispatch_control import STAGES,SERVICE_STAGES
        result=subprocess.run(["/usr/bin/python3",str(script)],cwd="/run/pb-suspend-preview",
                              env={"PATH":"/usr/bin:/bin","HOME":"/tmp","LANG":"C"},
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              timeout=13,check=False)
        detail=broker_result_projection(result,STAGES,SERVICE_STAGES)
    except subprocess.TimeoutExpired:
        detail=("wrapper_timeout","none")
    except Exception:
        detail=("wrapper_launch","none")
    if detail is None:
        diagnostic("BROKER_CONTROL_PASS")
    else:
        diagnostic("BROKER_CONTROL_HELD_STAGE_"+detail[0].upper())
        diagnostic("BROKER_CONTROL_HELD_SERVICE_"+detail[1].upper())
        # Terminal exact line comes *after* both fixed diagnostic lines.
        diagnostic("BROKER_CONTROL_HELD")
    return detail is None


def valid_tracefs_projection(observed):
    # Authorize only the fixed synthetic category inventory and numeric bounds.
    # No raw rows, paths, identities or variable diagnostics leave this guest.
    syscalls={f"sys_{direction}_{name}" for direction in ("enter","exit")
              for name in ("openat","read","close")}
    categories=syscalls|{"sched_process_fork","sched_process_exit"}
    loss={"overrun","commit overrun","dropped events"}
    fields={"state","event_ids","positive_counts","positive_loss","overflow_counts",
            "overflow_loss","overflow_observation","fd_object_causality_qualified",
            "stock_broker_causality_qualified"}
    if type(observed) is not dict or set(observed)!=fields:
        return False
    def numbers(key,keys,low,high):
        row=observed[key]
        return (type(row) is dict and set(row)==keys and
                all(type(value) is int and low<=value<=high for value in row.values()))
    return (observed["state"]=="observed_calibration"
            and observed["overflow_observation"]=="held_due_to_loss"
            and observed["fd_object_causality_qualified"] is False
            and observed["stock_broker_causality_qualified"] is False
            and numbers("event_ids",categories,1,65535)
            and len(set(observed["event_ids"].values()))==len(categories)
            and numbers("positive_counts",categories,1,128)
            and all(observed["positive_counts"][event]>=4 for event in syscalls)
            and numbers("positive_loss",loss,0,0)
            and numbers("overflow_counts",categories,0,65536)
            and numbers("overflow_loss",loss,0,1048576)
            and observed["overflow_loss"]["overrun"]>0
            and observed["overflow_counts"]["sys_enter_openat"]<8192)


def tracefs_result_projection(out,returncode,stages):
    # A valid child-held JSON diagnostic is independent of process exit code;
    # a positive requires exit zero and the entire exact projection.
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ValueError("duplicate optional field")
            value[key]=item
        return value
    if not out or len(out)>2048:return False,"unknown"
    try:observed=json.loads(out,object_pairs_hook=unique)
    except (ValueError,UnicodeError):return False,"unknown"
    if (type(observed) is dict and set(observed)=={"state","stage","fd_object_causality_qualified","stock_broker_causality_qualified"}
            and observed["state"]=="held" and type(observed["stage"]) is str and observed["stage"] in stages
            and observed["fd_object_causality_qualified"] is False and observed["stock_broker_causality_qualified"] is False):
        return False,observed["stage"]
    return (True,"unknown") if returncode==0 and valid_tracefs_projection(observed) else (False,"unknown")


def optional_tracefs_control():
    # Only exact manifest-admitted source and source-only guest invocation.
    # Separate process group bounds the entire control including descendants.
    script=Path("/run/pb-suspend-preview/tracefs_calibration.py")
    if not script.is_file():
        return
    process=None;observed=False;stage="unknown"
    try:
        from tracefs_calibration import STAGES
        process=subprocess.Popen(["/usr/bin/python3",str(script)],cwd="/run/pb-suspend-preview",
            env={"PATH":"/usr/bin:/bin","HOME":"/tmp","LANG":"C"},
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            start_new_session=True)
        try:
            out,_=process.communicate(timeout=17)
        except subprocess.TimeoutExpired:
            # Only the new owned process group, never an external PID/group.
            try:os.killpg(process.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:process.communicate(timeout=.5)
            except subprocess.TimeoutExpired:
                try:os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                process.communicate(timeout=.5)
            stage="timeout"
            raise RuntimeError("tracefs timed out")
        observed,stage=tracefs_result_projection(out,process.returncode,STAGES)
    except Exception:
        observed=False
    finally:
        if process is not None and process.poll() is None:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:process.wait(timeout=.5)
            except subprocess.TimeoutExpired:pass
    if observed:diagnostic("TRACEFS_CONTROL_PASS")
    else:
        diagnostic("TRACEFS_CONTROL_HELD_STAGE_"+stage.upper())
        diagnostic("TRACEFS_CONTROL_HELD")
    return observed


def optional_fd_causality(prerequisites):
    script=Path("/run/pb-suspend-preview/broker_fd_causality.py")
    if not script.is_file():return
    stage="unknown";process=None;passed=False
    if not prerequisites:
        diagnostic("FD_CAUSALITY_HELD_STAGE_PRIOR_CONTROLS")
        diagnostic("FD_CAUSALITY_HELD")
        return
    try:
        from broker_fd_causality import STAGES
        process=subprocess.Popen(["/usr/bin/python3",str(script)],cwd="/run/pb-suspend-preview",
            env={"PATH":"/usr/bin:/bin","HOME":"/tmp","LANG":"C"},stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
        try:raw,_=process.communicate(timeout=24)
        except subprocess.TimeoutExpired:
            stage="timeout"
            raise RuntimeError("finite FD control timed out") from None
        if 0<len(raw)<=1024:
            def unique(pairs):
                value={}
                for key,item in pairs:
                    if key in value:raise ValueError("duplicate finite FD field")
                    value[key]=item
                return value
            row=json.loads(raw,object_pairs_hook=unique)
            expected={"state":"finite_fd_causality_observed","objects":2,"legs_per_object":6,"monitor_copies":2,"monitor_closed":True,"service_writes":2,
                "unexplained_fd_transfers":0,"whole_broker_loss_accounted":False,"deferred_after_caller_exit":False,
                "qualifies_product":False}
            passed=(process.returncode==0 and type(row) is dict and row==expected and
                    all(type(row[k]) is type(v) for k,v in expected.items()))
            if (type(row) is dict and set(row)=={"state","stage","qualifies_product"} and row["state"]=="held"
                    and row["qualifies_product"] is False and type(row["stage"]) is str and row["stage"] in STAGES):
                stage=row["stage"]
    except Exception:passed=False
    finally:
        if process is not None and process.poll() is None:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:pass
    if passed:diagnostic("FD_CAUSALITY_PASS")
    else:
        diagnostic("FD_CAUSALITY_HELD_STAGE_"+stage.upper())
        diagnostic("FD_CAUSALITY_HELD")



DEFERRED_STAGES=frozenset({'prior_controls','timeout','launch','output','cleanup','unknown'})
DEFERRED_EXPECTED={'state':'private_deferred_stock_control_observed','one_request':True,'caller_terminal_before_effect':True,
                   'fd_identity_and_canary':True,'service_terminal':True,'finite_queue_effect_once':True,
                   'system_bus_qualified':False,'whole_broker_loss_accounted':False,'qualifies_product':False}


def deferred_projection(raw,status):
    if type(raw)is not bytes or not 0<len(raw)<=1024 or status!=0:return False
    def unique(pairs):
        row={}
        for key,value in pairs:
            if key in row:raise ValueError('duplicate deferred receipt')
            row[key]=value
        return row
    try:
        value=json.loads(raw,object_pairs_hook=unique)
        return type(value)is dict and value==DEFERRED_EXPECTED and all(type(value[k])is type(v) for k,v in DEFERRED_EXPECTED.items())
    except (ValueError,UnicodeError,RecursionError):return False


def optional_deferred_control(prerequisites):
    script=Path('/run/pb-suspend-preview/broker_deferred_control.py')
    if not script.is_file():return
    if not prerequisites:
        diagnostic('DEFERRED_CONTROL_HELD_STAGE_PRIOR_CONTROLS');diagnostic('DEFERRED_CONTROL_HELD');return
    process=None;passed=False;stage='launch'
    with tempfile.TemporaryFile() as output:
        try:
            def output_cap():resource.setrlimit(resource.RLIMIT_FSIZE,(2048,2048))
            process=subprocess.Popen(['/usr/bin/python3',str(script)],cwd='/run/pb-suspend-preview',
                env={'PATH':'/usr/bin:/bin','HOME':'/tmp','LANG':'C','PYTHONDONTWRITEBYTECODE':'1'},stdin=subprocess.DEVNULL,
                stdout=output,stderr=subprocess.DEVNULL,start_new_session=True,preexec_fn=output_cap)
            try:status=process.wait(timeout=25)
            except subprocess.TimeoutExpired:
                stage='timeout';raise RuntimeError('deferred control timeout') from None
            output.seek(0);raw=output.read(1025)
            stage='output';passed=deferred_projection(raw,status)
            # A result is not sufficient if the owned process group still exists.
            try:os.killpg(process.pid,0)
            except ProcessLookupError:pass
            else:passed=False;stage='cleanup'
        except Exception:passed=False
        finally:
            if process is not None and process.poll() is None:
                try:os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:stage='cleanup'
                passed=False
    if passed:diagnostic('DEFERRED_CONTROL_PASS')
    else:
        diagnostic('DEFERRED_CONTROL_HELD_STAGE_'+stage.upper());diagnostic('DEFERRED_CONTROL_HELD')
    return passed

def parse_guest_arguments(args):
    # Preserve exact old argument forms; one optional fixed GIO suffix.
    args=list(args);gio=None
    if len(args)>=7 and args[-6] in ("gio","gio-delay"):
        mode=args[-6];gio=tuple(args[-5:]);args=args[:-6]
        require(all(re.fullmatch(r"[0-9a-f]{64}" if i in (0,3,4) else r"[0-9a-f]{40}",value)
                    for i,value in enumerate(gio)),"native GIO identity")
        if mode=="gio-delay":
            require(len(args)==3 and args[2]=="ordinary","native delay requires ordinary packaged guest")
            gio=(*gio,True)
    require(len(args) in (1,2,3) and (len(args)!=3 or args[2]=="ordinary")
            and all(re.fullmatch(r"[0-9a-f]{64}",value) for value in args[:2]),"expected exact source manifest digest")
    return args,gio


def optional_native_gio(gio):
    if gio is None:return
    expected,candidate,tree,source,binary=gio[:5]
    delay=len(gio)==6 and gio[5] is True
    try:
        if __package__:
            from .native_logind_guest import run
        else:
            from native_logind_guest import run
        value=run(expected,candidate,tree,source)
        expected_value={"state":"read_only_native_preflight_closed","actual_read_only":True,
                        "inhibitor_acquired":False,"monitoring_enabled":False,"qualifies_product":False,
                        "candidate":candidate,"tree":tree,"manifest_sha256":expected,
                        "binary_sha256":binary,"source_sha256":source}
        require(type(value) is dict and value==expected_value and
                all(type(value[key]) is type(item) for key,item in expected_value.items()),
                "native GIO exact receipt")
        diagnostic("NATIVE_GIO_PREFLIGHT_PASS "+expected)
    except Exception:
        # Fixed exact manifest token only, no raw error, source/data or bus.
        diagnostic("NATIVE_GIO_PREFLIGHT_HELD "+expected)
        return
    if delay:
        try:
            observed=run(expected,candidate,tree,source,delay=True,prior=value,reviewed=True)
            expected_delay={**expected_value,"state":"no_work_native_delay_lease_closed","inhibitor_acquired":True,
                "inhibitor_released":True,"owner_worker_exercised":False,"sleep_exercised":False}
            require(type(observed) is dict and observed==expected_delay and
                    all(type(observed[k]) is type(v) for k,v in expected_delay.items()),"native delay exact receipt")
            diagnostic("NATIVE_GIO_DELAY_PASS "+expected)
        except Exception:
            diagnostic("NATIVE_GIO_DELAY_HELD "+expected)


def optional_stock_actuator():
    # Only present through the authenticated source seed, separate from S3.
    script=Path("/run/pb-suspend-preview/protected_stock_actuator.py")
    if not script.is_file():return
    passed=False;held_stage="unknown";mount_rows=None
    try:
        from protected_stock_actuator import RESULT,STAGES,MOUNT_DIAG_CAP,validate_mount_projection
        result=subprocess.run(["/usr/bin/python3",str(script)],cwd="/run/pb-suspend-preview",
                              env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"},
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              timeout=25,check=False)
        raw=result.stdout
        require(0<len(raw)<=MOUNT_DIAG_CAP,"stock actuator result unavailable")
        value=json.loads(raw)
        passed=(result.returncode==0 and type(value) is dict and value==RESULT and
                all(type(value[k]) is type(v) for k,v in RESULT.items()))
        if (type(value) is dict and set(value) in ({"state","stage","qualifies_recipient","qualifies_product"},{"state","stage","qualifies_recipient","qualifies_product","mount_projection"})
                and value["state"]=="held" and value["qualifies_recipient"] is False and value["qualifies_product"] is False
                and type(value["stage"]) is str and value["stage"] in STAGES and result.returncode!=0):
            held_stage=value["stage"]
            if held_stage.startswith('mount_') and "mount_projection" in value:
                mount_rows=validate_mount_projection(value["mount_projection"])
    except Exception:pass
    if not passed and mount_rows is not None:
        diagnostic("STOCK_MOUNT_DIAGNOSTIC "+json.dumps(mount_rows,separators=(',',':'),ensure_ascii=True))
    if not passed:diagnostic("STOCK_ACTUATOR_HELD_STAGE_"+held_stage.upper())
    diagnostic("STOCK_ACTUATOR_PASS" if passed else "STOCK_ACTUATOR_HELD")


def main():
    # Do not touch any host serial device or call sleep even on direct import.
    diagnostic("SCRIPT")
    require(text("/sys/class/dmi/id/product_serial")==SERIAL,"not designated guest")
    stage="preflight";packaged=None;ordinary=None;gio=None
    try:
        supplied=sys.argv[1:];media=None
        if len(supplied)>=8 and supplied[-7]=="startup-media":
            media=tuple(supplied[-6:]);supplied=supplied[:-7]
            require(len(supplied)==1 and all(re.fullmatch(pattern,value) for pattern,value in zip(
                (r"[0-9a-f]{64}",r"[0-9a-f]{40}",r"[0-9a-f]{40}",r"[1-9][0-9]{0,19}",r"[1-9][0-9]{0,19}",r"[0-9a-f]{64}"),media)),
                "startup media identity")
        args,gio=parse_guest_arguments(supplied)
        guest_guard(args[0])
        if len(args)>=2:
            from packaged_guest import PackagedGuest
            packaged=PackagedGuest(args[1])
        ordinary_requested=len(args)==3
        if ordinary_requested:
            try:
                from ordinary_packaged_guest import OrdinaryGuest
                ordinary=OrdinaryGuest(args[1])
            except Exception:ordinary=None
        stage="fixture";cycle_id=run_fixture(packaged,ordinary,ordinary_requested)
        if ordinary is not None:ordinary.close();ordinary=None
        if packaged is not None:packaged.close();packaged=None
        emit("fixture_complete",{"cleanup_complete":True,"cycle_id":cycle_id})
    except BaseException:
        # Only a fixed unqualified stage, never raw path or value.
        try:emit("failed",{"stage":stage})
        except Exception:pass
        raise
    finally:
        if ordinary is not None:ordinary.close()
        if packaged is not None:packaged.close()
    broker_ok=optional_broker_control()
    if len(args)==1:
        trace_ok=optional_tracefs_control()
        optional_fd_causality(broker_ok is True and trace_ok is True)
        # Independent of finite FD result; only the two prior actual controls.
        optional_deferred_control(broker_ok is True and trace_ok is True)
    if len(args)==1:optional_stock_actuator()
    if media is not None:
        probe=None
        try:
            import protected_startup_media_guest as probe
            probe.readback(*media)
            diagnostic("STARTUP_MEDIA_PASS "+media[0])
        except Exception:
            held_stage=probe.STAGE if probe is not None and probe.STAGE in probe.STAGES else "unknown"
            diagnostic("STARTUP_MEDIA_HELD_STAGE_"+held_stage.upper()+" "+media[0])
            diagnostic("STARTUP_MEDIA_HELD "+media[0])
    optional_native_gio(gio)


if __name__=="__main__":
    main()
