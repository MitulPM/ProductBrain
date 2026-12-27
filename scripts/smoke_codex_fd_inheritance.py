"""Optional actual pinned Codex FD-inheritance characterization, NOT confinement.

No agent turn/model/provider/account/credentials, product store or grant. Must
run only after independently observed exact startup in existing disposable
offline native preview. No ordinary endpoint, pathname socket or bearer.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

if __package__:
    from .smoke_linux_host_capability import is_trial, stock, TOOLS
    from .smoke_linux_codex_broker import proc, from_owner
else:
    from smoke_linux_host_capability import is_trial, stock, TOOLS
    from smoke_linux_codex_broker import proc, from_owner

REF="synthetic-selected#text"
PASSAGE=b"synthetic inherited channel only"
TOOL="productbrain_context_read"
SERVER="productbrain"
MAX_FRAME=256*1024
METHODS=frozenset(("initialize","initialized","thread/start","mcpServer/tool/call"))
HELPER_REASONS=frozenset(("fd_dup","fd_socket","fd_peer","nonce_receive","nonce_shape",
                          "nonce_send","reply_receive","reply_mismatch","peer_recheck","read_refused"))
HELPER_PREFIX="ProductBrain synthetic FD control held: "
GENERIC_ERROR={"isError":True,"content":[{"type":"text","text":"This exact passage is unavailable in the authorized workspace."}]}


class Held(ValueError):
    pass


def require(value, reason="guard"):
    if not value:
        raise Held(reason)


def response_error(packet):
    # Only standard, fixed error classes. Never copy a vendor message, data,
    # method name, or unrecognized error code from the host into diagnostics.
    error=packet.get("error")
    code=error.get("code") if type(error) is dict else None
    if type(code) is not int:return "rpc_error_malformed"
    return {-32700:"rpc_parse_error",-32600:"rpc_invalid_request",
            -32601:"rpc_method_missing",-32602:"rpc_invalid_params",
            -32603:"rpc_internal_error"}.get(code,"rpc_other_error")


def identity(path):
    info=path.stat()
    return info.st_dev,info.st_ino


def helper_read(fd, expected_pid, expected_start, reference, reason=lambda _:None):
    """One exact synthetic read over inherited FD, never open/connect a socket."""
    if reference!=REF:
        reason("read_refused")
        return None
    # A reused FD may be unrelated. Do not close, read, or write it before
    # verifying that it is the expected existing private socketpair endpoint.
    channel=None;stage="fd_dup"
    try:
        duplicate=os.dup(fd)
        stage="fd_socket"
        try:
            channel=socket.socket(fileno=duplicate)
        except BaseException:
            os.close(duplicate)
            raise
        require(channel.family==socket.AF_UNIX and
                channel.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET)
        stage="fd_peer"
        pid,uid,gid=struct.unpack("3i",channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
        require((pid,uid,gid)==(expected_pid,os.getuid(),os.getgid()) and proc(pid)[1]==expected_start)
        channel.settimeout(2)
        stage="nonce_receive"
        nonce=channel.recv(17)
        stage="nonce_shape"
        require(len(nonce)==16)
        stage="nonce_send"
        require(channel.send(nonce+b"R")==17)
        stage="reply_receive"
        reply=channel.recv(len(PASSAGE)+1)
        stage="reply_mismatch"
        require(reply==PASSAGE)
        stage="peer_recheck"
        require(proc(pid)[1]==expected_start)
        return {"reference":REF,"quote":PASSAGE.decode("ascii")}
    except (Held,OSError,ValueError,IndexError):
        reason(stage)
        return None
    finally:
        if channel is not None:
            channel.close()


class DiagnosticSink:
    """Project only the private synthetic helper's own fixed held result."""
    def __init__(self,sink,reason):
        self.sink=sink;self.reason=reason
    def write(self,raw):
        # The bounded shipped MCP server calls write once for a full internal
        # generated response. Do not alter success or other protocol frames.
        try:packet=json.loads(raw)
        except (ValueError,RecursionError):return self.sink.write(raw)
        stage=self.reason()
        if (type(packet) is dict and set(packet)=={"jsonrpc","id","result"} and packet["jsonrpc"]=="2.0"
                and packet["result"]==GENERIC_ERROR and type(stage) is str and stage in HELPER_REASONS):
            packet["result"]={"isError":True,"content":[{"type":"text","text":HELPER_PREFIX+stage}]}
            raw=json.dumps(packet,separators=(",",":"),ensure_ascii=True)+"\n"
        return self.sink.write(raw)
    def flush(self):return self.sink.flush()


def classify_tool_result(result):
    if type(result) is not dict:return "tool_result_mismatch"
    if result.get("isError") is True:
        for reason in HELPER_REASONS:
            if result.get("content")==[{"type":"text","text":HELPER_PREFIX+reason}]:
                return "helper_"+reason
        return "tool_error"
    if result.get("structuredContent")!={"reference":REF,"quote":PASSAGE.decode("ascii")}:
        return "tool_result_mismatch"
    return None


def helper():
    require(len(sys.argv)==5 and sys.argv[1]=="--helper")
    fd,pid,start=(int(x) for x in sys.argv[2:])
    require(64<=fd<=1024 and pid>1 and start>0)
    # Reuse the shipped fixed MCP stdio read protocol, no owner service.
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from engine.python.mcp_stdio import serve
    used=False;single=threading.Lock();failure=threading.local()
    def record(stage):
        if stage in HELPER_REASONS:failure.stage=stage
    def read(ref):
        nonlocal used
        record("read_refused")
        with single:
            if used or ref!=REF:return None
            used=True
        return helper_read(fd,pid,start,ref,record)
    serve(sys.stdin.buffer,DiagnosticSink(sys.stdout,lambda:getattr(failure,"stage",None)),read)


def allowed_notification(packet):
    # No server requests/auth/model transitions. Other informational host
    # notifications are ignored, never forwarded or logged.
    method=packet.get("method")
    return ("id" not in packet and isinstance(method,str)
            and not any(word in method.lower() for word in ("auth","account","login","token","turn/","item/")))


def exchange(process, method, params, sequence, state, overall_deadline):
    require(method in METHODS)
    packet={"jsonrpc":"2.0","method":method}
    if method!="initialized":packet["id"]=sequence
    if params is not None:packet["params"]=params
    process.stdin.write(json.dumps(packet,separators=(",",":")).encode("ascii")+b"\n")
    process.stdin.flush()
    if method=="initialized":return None
    deadline=min(time.monotonic()+12,overall_deadline)
    seen=0
    while time.monotonic()<deadline:
        if b"\n" not in state[0]:
            if not select.select([process.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                break
            raw=os.read(process.stdout.fileno(),8192)
            if not raw:raise Held("host_eof")
            state[0]+=raw
            require(len(state[0])<=MAX_FRAME,"frame_limit")
            continue
        line,state[0]=state[0].split(b"\n",1)
        seen+=1
        require(seen<=128,"message_limit")
        try:response=json.loads(line)
        except (ValueError,RecursionError):raise Held("invalid_json") from None
        require(type(response) is dict,"invalid_packet")
        if "method" in response:
            require(allowed_notification(response),
                    "server_request_forbidden" if "id" in response else "notification_forbidden")
            continue
        require(type(response.get("id")) is int and response["id"]==sequence,"response_id")
        if "error" in response:raise Held(response_error(response))
        require(type(response.get("result")) is dict,"result_shape")
        return response["result"]
    raise Held("response_timeout")


def broker(endpoint,pinned,host_exe,helper_exe,nonce,report,peer_handles):
    stage="nonce_send"
    try:
        endpoint.settimeout(8)
        endpoint.sendall(nonce)
        stage="nonce_receive"
        message,anc,flags,_=endpoint.recvmsg(18,socket.CMSG_SPACE(struct.calcsize("3i")))
        stage="nonce_check"
        require(not flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) and message==nonce+b"R" and len(anc)==1)
        stage="peer_credentials"
        level,kind,payload=anc[0]
        require((level,kind)==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS))
        peer,uid,gid=struct.unpack("3i",payload)
        require((uid,gid)==(os.getuid(),os.getgid()) and peer!=pinned[0])
        stage="peer_ancestry"
        require(identity(Path(f"/proc/{pinned[0]}/exe"))==host_exe and from_owner(peer,pinned))
        stage="peer_identity"
        helperfd=os.pidfd_open(peer)
        try:
            start=proc(peer)[1]
            require(identity(Path(f"/proc/{peer}/exe"))==helper_exe and from_owner(peer,pinned))
            require(not select.select([helperfd],[],[],0)[0] and proc(peer)[1]==start)
            # Keep exact authenticated helper pidfd through host teardown.
            peer_handles.append(helperfd)
            helperfd=None
            stage="passage_send"
            endpoint.sendall(PASSAGE)
            stage="peer_recheck"
            require(proc(peer)[1]==start and from_owner(peer,pinned))
            report.append("observed")
        finally:
            if helperfd is not None:os.close(helperfd)
    except (Held,OSError,ValueError,IndexError):
        report.append(stage)


def run(binary,root):
    profile=root/"profile";project=root/"project";runtime=root/"runtime"
    for folder in (profile,project,runtime):folder.mkdir(mode=0o700)
    stage="setup";process=None;worker=None;pidfd=None;peer_handles=[];report=[]
    overall_deadline=time.monotonic()+26
    parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_CLOEXEC)
    with parent,child:
        inherited=fcntl.fcntl(child.fileno(),fcntl.F_DUPFD_CLOEXEC,64)
        child.close()
        try:
            python=TOOLS["python3"]
            require(stock(python))
            parent.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            script=Path(__file__).resolve(strict=True)
            (profile/"config.toml").write_text(
                f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
                '[mcp_servers.productbrain]\n'
                f'command = {json.dumps(str(python))}\n'
                f'args = {json.dumps([str(script),"--helper",str(inherited),str(os.getpid()),str(proc(os.getpid())[1])])}\n'
                f'cwd = {json.dumps(str(project))}\nstartup_timeout_sec = 8\ntool_timeout_sec = 10\n')
            env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(profile),
                 "CODEX_HOME":str(profile),"TMPDIR":str(runtime),"XDG_RUNTIME_DIR":str(runtime),
                 "XDG_CONFIG_HOME":str(profile),"XDG_DATA_HOME":str(profile),"XDG_CACHE_HOME":str(profile)}
            git=Path("/usr/bin/git")
            require(stock(git))
            subprocess.run([str(git),"init","-q","--template=",str(project)],env=env,
                           stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                           check=True,timeout=3)
            stage="host_start"
            process=subprocess.Popen([str(binary),"app-server","--listen","stdio://"],cwd=project,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                pass_fds=(inherited,),start_new_session=True)
            os.close(inherited);inherited=-1
            pidfd=os.pidfd_open(process.pid)
            pinned=(process.pid,proc(process.pid)[1],pidfd)
            host_exe=identity(binary)
            require(identity(Path(f"/proc/{process.pid}/exe"))==host_exe)
            state=[b""]
            stage="initialize"
            ready=exchange(process,"initialize",{"clientInfo":{"name":"pb-fd-control","version":"1"}},1,state,overall_deadline)
            require(isinstance(ready.get("userAgent"),str) and re.search(r"\b0\.172\.0(?:-alpha\.2)?\b",ready["userAgent"]))
            exchange(process,"initialized",None,2,state,overall_deadline)
            stage="thread_start"
            thread=exchange(process,"thread/start",{"cwd":str(project),"ephemeral":True,
                "approvalPolicy":"never","sandbox":"read-only"},3,state,overall_deadline).get("thread",{}).get("id")
            require(isinstance(thread,str) and 1<=len(thread)<=128)
            stage="direct_tool"
            report=[]
            worker=threading.Thread(target=broker,args=(parent,pinned,host_exe,identity(python),secrets.token_bytes(16),report,peer_handles),daemon=True)
            worker.start()
            result=exchange(process,"mcpServer/tool/call",{"threadId":thread,"server":SERVER,
                "tool":TOOL,"arguments":{"reference":REF}},4,state,overall_deadline)
            # Distinguish an actual MCP held/wrong result before waiting for
            # the broker. No tool result alone can establish a successful read.
            reason=classify_tool_result(result)
            require(reason is None,reason)
            worker.join(3)
            require(not worker.is_alive(),"broker_pending")
            if report!=["observed"]:
                return {"state":"fd-inheritance-held","phase":"inherited_channel",
                        "broker_stage":report[0] if report else "pending"}
            require(result.get("isError") is not True,"tool_error")
            require(result.get("structuredContent")=={"reference":REF,"quote":PASSAGE.decode("ascii")},
                    "tool_result_mismatch")
            return {"state":"synthetic-inherited-channel-observed","phase":"direct_tool_return"}
        except (Held,OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError,AttributeError) as failure:
            result={"state":"fd-inheritance-held","phase":stage}
            if stage=="direct_tool":
                # The exception is internal, with a fixed literal reason.
                # Never stringify OS/JSON/subprocess exceptions or vendor data.
                result["reason"]=failure.args[0] if isinstance(failure,Held) and failure.args else "transport_failure"
                # Snapshot before cleanup, which deliberately shuts down the peer.
                result["broker_stage"]=report[0] if report else "pending"
            return result
        finally:
            if inherited>=0:os.close(inherited)
            # Closing the endpoint cancels a pending control. No persistent
            # helper or channel; kill only the dedicated owned host group.
            try:parent.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            cleanup_ok=True
            try:
                if worker is not None:
                    worker.join(3)
                    cleanup_ok=not worker.is_alive()
                if process is not None:
                    try:os.killpg(process.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        cleanup_ok=False
                        os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=2)
                    for stream in (process.stdin,process.stdout):stream.close()
            finally:
                if worker is not None and worker.is_alive():worker.join(2)
                for helperfd in peer_handles:
                    try:
                        if not select.select([helperfd],[],[],2)[0]:
                            cleanup_ok=False
                            signal.pidfd_send_signal(helperfd,signal.SIGKILL)
                            require(select.select([helperfd],[],[],2)[0])
                    finally:
                        os.close(helperfd)
                if pidfd is not None:os.close(pidfd)
            require(cleanup_ok and (worker is None or not worker.is_alive()))


def main():
    require(is_trial(os.environ) and os.environ.get("PB_CODEX_FD_CHARACTERIZATION")=="1"
            and os.environ.get("PB_CODEX_STARTUP_OBSERVED")=="1" and os.geteuid()!=0)
    previous=os.environ.get("PB_STARTUP_PARENT_NET","")
    require(re.fullmatch(r"net:\[[0-9]+\]",previous) and os.readlink("/proc/self/ns/net")!=previous
        and {line.split(":",1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:] if ":" in line}=={"lo"})
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    binary=runner/"productbrain-codex-host/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex"
    info=binary.stat()
    expected=os.environ.get("PB_CODEX_STARTUP_SHA256","")
    with binary.open("rb") as source:digest=hashlib.file_digest(source,"sha256").hexdigest()
    require(binary.resolve(strict=True)==binary and info.st_uid==os.getuid()
            and stat.S_ISREG(info.st_mode) and not info.st_mode&0o022
            and re.fullmatch(r"[a-f0-9]{64}",expected) and digest==expected)
    with tempfile.TemporaryDirectory(prefix="pb-fd-control-",dir=runner) as folder:
        result=run(binary,Path(folder))
    print(json.dumps({"kind":"codex-inherited-channel-characterization","qualifies_product":False,
        "qualifies_recipient":False,"confined":False,**result},sort_keys=True))


if __name__=="__main__":
    try:
        if sys.argv[1:2]==["--helper"]:helper()
        elif len(sys.argv)==1:main()
        else:raise Held()
    except (Held,OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError):
        raise SystemExit("Synthetic inherited channel characterization held.") from None
