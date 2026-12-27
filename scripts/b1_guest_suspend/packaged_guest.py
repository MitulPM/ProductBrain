"""Opt-in same-build packaged owner within the isolated, NIC-less guest.

Root wrapper handles read-only ISO admission; unprivileged child authenticates
its own packaged owner and retains the same process across the one real S3.
No code in this module itself requests sleep.
"""
from contextlib import contextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import sqlite3
import stat
import struct
import subprocess
import sys
import time
from uuid import uuid4

SERIAL="ProductBrain-B1-Suspend-Guest ds=nocloud"
ROOT=Path("/run/pb-suspend-packaged")
# Normal guest executable installation location; /run can be noexec.
EXEC_ROOT=Path("/opt/pb-suspend-packaged-exec")
ENGINE=EXEC_ROOT/"productbrain-engine"
EXEC_TMP=EXEC_ROOT/"tmp"
UID=65534
MAX_ENGINE=64*1024**2
MAX_LINE=2048
JOURNAL="fixture-suspend-jobs-v1.sqlite3"
FIELDS={"candidate","tree","package_sha256","engine_sha256","engine_size","package","version","architecture"}
CONTROL_STAGES=frozenset({"guard","manifest","home","run_noexec","handshake_launch","handshake_return","handshake_identity",
    "unmarked_owner_boot","unmarked_owner_ready","unmarked_denial","unmarked_cleanup","marked_marker",
    "marked_owner_boot","marked_owner_ready","prepare_command","prepare_operation","prepare_snapshot","prepare_receipt",
    "resume_command","resume_operation","ack","cold_owner","cleanup"})
WRAPPER_STAGES=frozenset({"start","prepare","resume"})
FIXTURE_STAGES=frozenset({"start","initialized","policy_wait","policy_ready","source_ready","prepare","prepared","worker_ready"})
PASS_FIELDS={"same_owner","before_ack","expired_worker_denied","fresh_fence","one_effect_per_job","cold_replay","ordinary_denied","cleanup_complete"}


def require(ok,message):
    if not ok:raise RuntimeError(message)


def sha(path):
    with path.open("rb") as file:return hashlib.file_digest(file,"sha256").hexdigest()


def manifest(raw,expected):
    require(len(raw)<=4096 and hashlib.sha256(raw).hexdigest()==expected,"packaged manifest digest")
    def unique(rows):
        result={}
        for k,v in rows:
            require(k not in result,"duplicate packaged manifest field");result[k]=v
        return result
    value=json.loads(raw,object_pairs_hook=unique)
    require(type(value) is dict and set(value)==FIELDS,"packaged manifest shape")
    require(all(type(value[k]) is str and re.fullmatch(r"[0-9a-f]{40}",value[k]) for k in ("candidate","tree")) and
            all(type(value[k]) is str and re.fullmatch(r"[0-9a-f]{64}",value[k]) for k in ("package_sha256","engine_sha256")) and
            type(value["engine_size"]) is int and 0<value["engine_size"]<=MAX_ENGINE and
            (value["package"],value["version"],value["architecture"])==("product-brain","0.0.3","amd64"),"packaged manifest identity")
    return value


def identity(pid):
    proc=Path("/proc")/str(pid)
    info=proc.stat();parts=(proc/"stat").read_text().rsplit(")",1)[1].split()
    return (pid,int(parts[19]),info.st_uid,int(parts[1]))


def belongs(process,pid):
    for _ in range(4):
        if pid==process.pid:return True
        if pid<=1:return False
        pid=identity(pid)[3]
    return False


def line(stream,timeout):
    # Bounded partial frames, no arbitrary log forwarding or buffered
    # readline that could wait indefinitely after one unexpected byte.
    deadline=time.monotonic()+timeout;raw=bytearray()
    while len(raw)<MAX_LINE:
        remaining=deadline-time.monotonic()
        require(remaining>0 and bool(select.select([stream],[],[],remaining)[0]),"packaged controller timeout")
        bit=os.read(stream.fileno(),1);require(bit,"packaged controller EOF")
        raw.extend(bit)
        if bit==b"\n":return json.loads(raw)
    raise RuntimeError("packaged controller frame")


def sendline(stream,value):
    stream.write(json.dumps(value,separators=(",",":"),sort_keys=True).encode("ascii")+b"\n");stream.flush()


@contextmanager
def owner(engine,workspace,runtime,home,*,temp=None):
    # Import only the framed transport, never LocalJobs or the fixture source.
    from engine.python.workspace_ipc import MAX_DESKTOP_FRAME,_send_frame,_read_frame
    env={"PATH":"/usr/bin:/bin","HOME":str(home),"TMPDIR":str(temp if temp is not None else home),"XDG_DATA_HOME":str(home),"XDG_CONFIG_HOME":str(home),"LANG":"C"}
    endpoint=None
    process=subprocess.Popen([str(engine),"--workspace-owner"],cwd=home,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        sendline(process.stdin,{"workspace":str(workspace),"runtime":str(runtime)})
        status=line(process.stdout,15)
        require(type(status) is dict and set(status)=={"state","workspace","incarnation","pid","endpoint"}
                and status["state"]=="owned" and type(status["pid"]) is int and status["pid"]>1 and belongs(process,status["pid"])
                and type(status["incarnation"]) is str and re.fullmatch(r"[0-9a-f]{32}",status["incarnation"])
                and type(status["workspace"]) is str and re.fullmatch(r"[0-9a-f]+:[0-9a-f]+",status["workspace"]),"packaged owner unavailable")
        record_path=workspace/".productbrain.owner.json";info=record_path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1 and info.st_size<=512,"packaged owner record")
        record=json.loads(record_path.read_text())
        require(record=={"workspace":status["workspace"],"incarnation":status["incarnation"],"pid":status["pid"],"desktop_key":record.get("desktop_key")} and
                type(record["desktop_key"]) is str and re.fullmatch(r"[0-9a-f]{32}",record["desktop_key"]),"packaged owner binding")
        endpoint=runtime/(status["incarnation"]+".sock")
        require(str(endpoint)==status["endpoint"] and endpoint.is_socket(),"packaged owner endpoint")
        original=identity(status["pid"])
        require(original[2]==os.geteuid()==UID,"packaged owner uid")
        def send(value):
            require(identity(status["pid"])==original and process.poll() is None,"packaged owner incarnation changed")
            nonce=uuid4().hex
            request={"version":1,"workspace":status["workspace"],"incarnation":status["incarnation"],"operation":"job_fixture",
                     "nonce":nonce,"key":record["desktop_key"],"value":value}
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.settimeout(5);conn.connect(str(endpoint))
                peer=struct.unpack("3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                require(peer[:2]==(status["pid"],UID),"wrong packaged IPC peer")
                _send_frame(conn,request,MAX_DESKTOP_FRAME);reply=_read_frame(conn,MAX_DESKTOP_FRAME)
            require(reply=={"version":1,"workspace":status["workspace"],"incarnation":status["incarnation"],
                            "operation":"job_fixture_result","nonce":nonce,"value":reply.get("value")},"packaged reply binding")
            return reply["value"]
        yield send,original,status["incarnation"]
    finally:
        if process.stdin:process.stdin.close()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5);raise RuntimeError("packaged owner did not exit")
        if process.stdout:process.stdout.close()
        require(process.returncode==0,"packaged owner exit failed")
        if endpoint is not None:require(not endpoint.exists() and not (workspace/".productbrain.owner.json").exists(),"packaged owner cleanup incomplete")


def snapshot(path):
    info=path.lstat();require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o600,"packaged journal identity")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        rows=db.execute("SELECT id,state,fence,expires,digest FROM jobs ORDER BY id").fetchall()
        results=db.execute("SELECT job,input_digest,result,receipt FROM results ORDER BY job").fetchall()
    after=path.lstat();require((after.st_dev,after.st_ino)==(info.st_dev,info.st_ino),"packaged journal replaced")
    return rows,results


def validate_snapshot(value,complete):
    rows,results=value
    body=json.dumps({"case":"Guest comments","evidence":"fixture#text"},sort_keys=True,separators=(",",":"))
    expected=hashlib.sha256(body.encode("ascii")).hexdigest()
    effect=json.dumps({"result":"Existing editors retain access"},sort_keys=True,separators=(",",":"))
    a,b="guest-commit-a","guest-expire-b"
    require(len(rows)==2 and rows[0]==(a,"done",1,None,expected) and
            (rows[1]==(b,"done",2,None,expected) if complete else
             rows[1][:3]==(b,"leased",1) and type(rows[1][3]) is int and rows[1][4]==expected),"packaged job rows mismatch")
    wanted=(a,b) if complete else (a,)
    require(len(results)==len(wanted),"packaged result count mismatch")
    for job,row in zip(wanted,results,strict=True):
        receipt=hashlib.sha256((job+":"+expected+":"+effect).encode("ascii")).hexdigest()
        require(row==(job,expected,effect,receipt),"packaged result receipt mismatch")


def executable_mount(path):
    return not (os.statvfs(path).f_flag & os.ST_NOEXEC)


def exact_directory(path,uid,mode):
    info=path.lstat()
    require(path.resolve()==path and stat.S_ISDIR(info.st_mode) and
            info.st_uid==uid and stat.S_IMODE(info.st_mode)==mode,"packaged directory identity")
    return info


def executable_parent():
    parent=EXEC_ROOT.parent
    info=parent.lstat()
    require(parent.resolve()==parent and stat.S_ISDIR(info.st_mode) and
            info.st_uid==0 and not (info.st_mode & 0o022),"packaged executable parent")
    require(executable_mount(parent),"packaged executable parent unavailable")


def executable_identity(evidence,stage):
    exact_directory(EXEC_ROOT,0,0o755)
    exact_directory(EXEC_TMP,UID,0o700)
    info=ENGINE.lstat()
    require(ENGINE.resolve()==ENGINE and stat.S_ISREG(info.st_mode) and info.st_uid==0 and
            stat.S_IMODE(info.st_mode)==0o555 and info.st_nlink==1 and
            info.st_size==evidence["engine_size"] and sha(ENGINE)==evidence["engine_sha256"],
            "packaged executable identity")
    if not (executable_mount(ENGINE) and executable_mount(EXEC_TMP)):
        stage("run_noexec")
        raise RuntimeError("packaged execution mount unavailable")
    return ENGINE


def remove_executable_tree(original):
    executable_parent()
    current=exact_directory(EXEC_ROOT,0,0o755)
    require((current.st_dev,current.st_ino)==original,"packaged executable root replaced")
    shutil.rmtree(EXEC_ROOT)


def controller(expected,stage):
    stage("guard")
    require(os.geteuid()==UID and {p.name for p in Path("/sys/class/net").iterdir()}=={"lo"},"wrong packaged controller scope")
    require(ROOT.is_dir() and ROOT.resolve()==ROOT and ROOT.stat().st_uid==UID and stat.S_IMODE(ROOT.stat().st_mode)==0o700,"packaged private root")
    stage("manifest")
    evidence=manifest((ROOT/"manifest.json").read_bytes(),expected)
    engine=executable_identity(evidence,stage)
    stage("home")
    home=ROOT/"home";home.mkdir(mode=0o700)
    challenge=uuid4().hex
    env={"PATH":"/usr/bin:/bin","HOME":str(home),"TMPDIR":str(EXEC_TMP),"LANG":"C"}
    stage("handshake_launch")
    reply=subprocess.run([str(engine),"--handshake",challenge],cwd=home,env=env,stderr=subprocess.DEVNULL,stdout=subprocess.PIPE,timeout=15,check=True).stdout
    stage("handshake_identity")
    require(json.loads(reply)=={"engine":"productbrain","engine_version":"0.0.3-dev","protocol_version":1,"target_arch":"x86_64","target_os":"linux","challenge":challenge},"packaged version handshake")
    stage("handshake_return")
    runtime=ROOT/"r";runtime.mkdir(mode=0o700)
    workspace=ROOT/"org.productbrain.desktop"/"workspace-v1";workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
    path=workspace/JOURNAL
    stage("unmarked_owner_boot")
    with owner(engine,workspace,runtime,home,temp=EXEC_TMP) as (send,_,_):
        stage("unmarked_owner_ready")
        stage("unmarked_denial")
        require(send("suspend-prepare")=={"state":"unavailable"} and not path.exists(),"ordinary packaged fixture denied")
        stage("unmarked_cleanup")
    stage("marked_marker")
    (ROOT/".productbrain-draft-smoke").write_bytes(b"fixture!\n")
    stage("marked_owner_boot")
    with owner(engine,workspace,runtime,home,temp=EXEC_TMP) as (send,incarnation,token):
        stage("marked_owner_ready")
        sendline(sys.stdout.buffer,{"state":"initialized"})
        stage("prepare_command")
        require(sys.stdin.buffer.readline(32)==b"prepare\n","packaged controller prepare command")
        stage("prepare_operation")
        prepared=send("suspend-prepare")
        require(type(prepared) is dict and set(prepared)=={"state","expires","fence"} and prepared["state"]=="suspend_prepared"
                and type(prepared["expires"]) is int and type(prepared["fence"]) is int and prepared["fence"]==1,"packaged prepare boundary")
        stage("prepare_snapshot")
        before=snapshot(path);rows,results=before;validate_snapshot(before,False)
        stage("prepare_receipt")
        require(rows[1][3]==prepared["expires"] and time.time_ns()//1_000_000<prepared["expires"],"packaged effect before ack")
        sendline(sys.stdout.buffer,{"state":"prepared","expires":prepared["expires"]})
        stage("resume_command")
        require(sys.stdin.buffer.readline(32)==b"resume\n","packaged controller command")
        require(identity(incarnation[0])==incarnation and snapshot(path)==before and time.time_ns()//1_000_000>=prepared["expires"],"packaged owner or lease changed during S3")
        stage("resume_operation")
        resumed=send("suspend-resume")
        require(resumed=={"state":"suspend_resumed","former_denied":True,"fresh_fence":2,"results":2},"packaged former worker refusal")
        stage("ack")
        ack=send("suspend-ack")
        require(ack=={"state":"suspend_acknowledged","receipt":results[0][3]} and send("suspend-ack")=={"state":"unavailable"},"packaged exact held ack")
        cold=send("suspend-reopen")
        require(cold.get("state")=="suspend_reopened" and cold.get("results")==2 and cold["receipts"][0]==ack["receipt"],"packaged receipt recovery")
        final=snapshot(path);validate_snapshot(final,True)
        require(final[1][0]==results[0] and cold["receipts"]==[r[3] for r in final[1]],"packaged independent exact result proof")
    stage("cold_owner")
    with owner(engine,workspace,runtime,home,temp=EXEC_TMP) as (send,new_owner,new_token):
        require(new_token!=token and send("suspend-reopen")==cold and send("suspend-reopen")==cold and snapshot(path)==final,"packaged cold replay")
    stage("cleanup")
    sendline(sys.stdout.buffer,{"state":"passed",**{key:True for key in PASS_FIELDS}})


def controller_frame(stream,timeout,wrapper_stage,diagnostic):
    require(wrapper_stage in WRAPPER_STAGES,"invalid packaged wrapper stage")
    try:result=line(stream,timeout)
    except Exception:
        diagnostic("PACKAGED_WRAPPER_STAGE_"+wrapper_stage.upper())
        raise RuntimeError("packaged controller frame held") from None
    if type(result) is dict and result.get("state")=="held":
        if set(result)=={"state","stage"} and type(result["stage"]) is str and result["stage"] in CONTROL_STAGES:
            diagnostic("PACKAGED_CONTROL_HELD_STAGE_"+result["stage"].upper())
        else:diagnostic("PACKAGED_WRAPPER_STAGE_"+wrapper_stage.upper())
        raise RuntimeError("packaged controller held")
    return result


def run_controller(expected,output):
    current="guard"
    def stage(value):
        nonlocal current
        require(value in CONTROL_STAGES,"invalid packaged stage")
        current=value
    try:controller(expected,stage)
    except Exception:
        sendline(output,{"state":"held","stage":current})
        raise SystemExit(1) from None


class PackagedGuest:
    def __init__(self,expected):
        require(os.geteuid()==0 and Path("/sys/class/dmi/id/product_serial").read_text().strip()==SERIAL and
                {p.name for p in Path("/sys/class/net").iterdir()}=={"lo"},"wrong packaged guest scope")
        require(subprocess.run(["systemd-detect-virt","--vm"],capture_output=True,timeout=5,check=True).stdout.strip()==b"qemu","wrong packaged guest virtualization")
        executable_parent()
        # Exclusive creation on a normal executable guest filesystem, never a remount.
        EXEC_ROOT.mkdir(mode=0o755)
        EXEC_ROOT.chmod(0o755)
        identity_info=exact_directory(EXEC_ROOT,0,0o755)
        self.exec_identity=(identity_info.st_dev,identity_info.st_ino)
        try:
            self.admit(expected)
        except BaseException:
            remove_executable_tree(self.exec_identity)
            raise

    def admit(self,expected):
        ROOT.mkdir(mode=0o700)
        root_info=ROOT.lstat()
        self.data_identity=(root_info.st_dev,root_info.st_ino)
        mount=ROOT/"media";mount.mkdir(mode=0o700)
        device=Path("/dev/disk/by-label/PBENGINE").resolve(strict=True)
        require(re.fullmatch(r"/dev/vd[b-z]",str(device)) and stat.S_ISBLK(device.stat().st_mode),"packaged data device")
        require(subprocess.run(["blockdev","--getro",str(device)],capture_output=True,timeout=5,check=True).stdout.strip()==b"1","packaged data not readonly")
        subprocess.run(["mount","-t","iso9660","-o","ro,nodev,nosuid,noexec",str(device),str(mount)],capture_output=True,timeout=10,check=True)
        try:
            require({p.name for p in mount.iterdir()}=={"manifest.json","productbrain-engine"},"packaged ISO inventory")
            manifest_path=mount/"manifest.json";metadata=manifest_path.lstat()
            require(stat.S_ISREG(metadata.st_mode) and 0<metadata.st_size<=4096,"packaged ISO manifest")
            raw=manifest_path.read_bytes();self.evidence=manifest(raw,expected)
            source=mount/"productbrain-engine";info=source.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size==self.evidence["engine_size"] and sha(source)==self.evidence["engine_sha256"],"packaged ISO engine mismatch")
            engine=ENGINE
            with source.open("rb") as input,engine.open("xb") as output:shutil.copyfileobj(input,output,1024*1024)
            (ROOT/"manifest.json").write_bytes(raw)
            require(sha(engine)==self.evidence["engine_sha256"],"packaged copy mismatch")
        finally:
            subprocess.run(["umount",str(mount)],capture_output=True,timeout=10,check=True)
            mount.rmdir()
        os.chown(engine,0,0);engine.chmod(0o555)
        EXEC_TMP.mkdir(mode=0o700)
        os.chown(EXEC_TMP,UID,UID);EXEC_TMP.chmod(0o700)
        for path,mode in ((ROOT/"manifest.json",0o400),(ROOT,0o700)):
            os.chown(path,UID,UID);path.chmod(mode)
        self.expected=expected;self.process=None;self.child=None;self.ready=None

    def start(self,diagnostic=lambda _:None):
        require(self.process is None,"packaged controller already started")
        self.process=subprocess.Popen(["/usr/bin/python3",str(Path(__file__).resolve()),"controller",self.expected],cwd=ROOT,
            env={"PATH":"/usr/bin:/bin","HOME":str(ROOT),"TMPDIR":str(EXEC_TMP),"LANG":"C","PYTHONDONTWRITEBYTECODE":"1"},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,user=UID,group=UID,extra_groups=[],umask=0o077,start_new_session=True)
        self.child=identity(self.process.pid)
        require(controller_frame(self.process.stdout,60,"start",diagnostic)=={"state":"initialized"},"packaged controller initialization")

    def prepare(self,diagnostic=lambda _:None):
        # Commit only immediately before the other fixture lease; do not let
        # package startup or the 60-second interval consume the lease.
        require(self.process is not None and self.ready is None and identity(self.process.pid)==self.child,"packaged controller not initialized")
        self.process.stdin.write(b"prepare\n");self.process.stdin.flush()
        result=controller_frame(self.process.stdout,5,"prepare",diagnostic)
        require(type(result) is dict and set(result)=={"state","expires"} and result["state"]=="prepared" and type(result["expires"]) is int and
                time.time_ns()//1_000_000<result["expires"],"packaged readiness unavailable")
        self.ready=result

    def resume(self,diagnostic=lambda _:None):
        require(self.ready is not None and identity(self.process.pid)==self.child and time.time_ns()//1_000_000>=self.ready["expires"],"packaged controller not preserved")
        self.process.stdin.write(b"resume\n");self.process.stdin.flush()
        result=controller_frame(self.process.stdout,45,"resume",diagnostic)
        require(type(result) is dict and result=={"state":"passed",**{key:True for key in PASS_FIELDS}} and
                all(type(result[k]) is bool for k in PASS_FIELDS),"packaged recovery proof incomplete")
        self.process.stdin.close();require(self.process.wait(timeout=5)==0 and self.process.stdout.read(1)==b"","packaged controller cleanup")
        return {key:True for key in PASS_FIELDS}

    def close(self):
        if self.process is not None:
            interrupted=self.process.poll() is None
            if interrupted:
                self.process.terminate()
                try:self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=5)
            if not self.process.stdin.closed:self.process.stdin.close()
            self.process.stdout.close()
            # On held/forced controller shutdown a nested owner may still be
            # unwinding. Let the outer disposable VM teardown own that case.
            require(not interrupted and self.process.returncode==0,"packaged controller cleanup held")
        # Root removes only the exact created private tree after owner exit.
        data=exact_directory(ROOT,UID,0o700)
        require((data.st_dev,data.st_ino)==self.data_identity,"packaged data root replaced")
        shutil.rmtree(ROOT)
        remove_executable_tree(self.exec_identity)


if __name__=="__main__":
    require(len(sys.argv)==3 and sys.argv[1]=="controller","fixed controller command")
    run_controller(sys.argv[2],sys.stdout.buffer)
