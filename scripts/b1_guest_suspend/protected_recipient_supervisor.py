"""Unwired private guest supervisor for a named, synthetic protected recipient.

No general process launcher, owner data, actual provider, model turn, account,
inherited FD workaround, or production grant. Independent stock service
qualification is required before even attempting the fixed guest entry.
"""
import base64
import json
import os
from pathlib import Path
import re
import select
import selectors
import socket
import sqlite3
import stat
import struct
import subprocess
import time

if __package__:
    from . import protected_recipient_service as service, protected_recipient_isolation as isolation, protected_recipient_terminal as terminal
else:
    import protected_recipient_service as service
    import protected_recipient_isolation as isolation
    import protected_recipient_terminal as terminal

SUPERVISOR_REVIEWED=False
REF="synthetic-selected#text"
FOREIGN="synthetic-excluded#text"
PASSAGE="Synthetic protected recipient passage."
TOOL="productbrain_context_read"
MAX_FRAME=256*1024
MAX_TOTAL=2*1024*1024
MAX_MESSAGES=128
ENV={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"}
MODES=frozenset({"positive","wrong_scope","queued_revoke","inflight_revoke","expired"})
# Only known informational notifications; all server requests/auth/turn/item
# and unknown protocol changes hold rather than broaden the harness.
NOTIFICATIONS=frozenset({"thread/started","mcpServer/startupStatus/updated","skills/changed","config/warning"})
CREDS=struct.Struct("3i")


def require(ok):service.require(ok)


def unique(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_FRAME)
    try:
        return json.loads(raw,object_pairs_hook=service.unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError,UnicodeError,RecursionError):
        raise service.Held("Protected recipient protocol held.") from None


def packet(method,thread=None,mode="positive"):
    require(mode in MODES)
    if method=="initialize":
        value={"jsonrpc":"2.0","id":1,"method":method,"params":{"clientInfo":{"name":"pb-protected-recipient","version":"1"}}}
    elif method=="initialized":
        value={"jsonrpc":"2.0","method":method}
    elif method=="thread/start":
        value={"jsonrpc":"2.0","id":3,"method":method,"params":{"cwd":"/data/project",
                  "ephemeral":True,"approvalPolicy":"never","sandbox":"read-only"}}
    elif method=="mcpServer/tool/call":
        require(type(thread) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",thread))
        value={"jsonrpc":"2.0","id":4,"method":method,"params":{"threadId":thread,
                  "server":"productbrain","tool":TOOL,
                  "arguments":{"reference":FOREIGN if mode=="wrong_scope" else REF}}}
    else:raise service.Held("Protected recipient protocol held.")
    return json.dumps(value,separators=(",",":"),ensure_ascii=True).encode("ascii")+b"\n"


def response(raw,sequence):
    row=unique(raw)
    require(type(row) is dict and row.get("jsonrpc")=="2.0")
    if "method" in row:
        require(set(row)<={"jsonrpc","method","params"} and type(row["method"]) is str
                and row["method"] in NOTIFICATIONS)
        return None
    require(set(row)=={"jsonrpc","id","result"} and type(row["id"]) is int
            and row["id"]==sequence and type(row["result"]) is dict)
    return row["result"]


def tool_result(result,mode):
    require(mode in MODES and type(result) is dict)
    if mode=="positive":
        require(result=={"content":[{"type":"text","text":PASSAGE}],
                         "structuredContent":{"reference":REF,"quote":PASSAGE}})
    else:
        require(result=={"isError":True,"content":[{"type":"text","text":
                 "This exact passage is unavailable in the authorized workspace."}]})
    return True


class FixedPipe:
    """Bounded ordinary app-server client. No alternate methods or raw logs."""
    def __init__(self,process,deadline,listener=None,receive=None):
        self.process=process;self.deadline=deadline;self.listener=listener;self.receive=receive
        self.pending=b"";self.total=0;self.messages=0;self.stderr=0
        for stream in (process.stdin,process.stdout,process.stderr):
            require(stream is not None and stat.S_ISFIFO(os.fstat(stream.fileno()).st_mode))
            os.set_blocking(stream.fileno(),False)

    def write(self,raw):
        # A single fixed request is <= PIPE_BUF; do not partially retry.
        require(len(raw)<=4096 and time.monotonic()<self.deadline)
        require(select.select([], [self.process.stdin], [], min(2,max(0,self.deadline-time.monotonic())))[1])
        require(os.write(self.process.stdin.fileno(),raw)==len(raw))

    def exchange(self,method,sequence,thread=None,mode="positive"):
        self.write(packet(method,thread,mode))
        if method=="initialized":return None
        end=min(self.deadline,time.monotonic()+12)
        with selectors.DefaultSelector() as sel:
            sel.register(self.process.stdout,selectors.EVENT_READ,"out")
            sel.register(self.process.stderr,selectors.EVENT_READ,"err")
            # Broker service occurs synchronously on the trusted owner
            # thread; no SQLite connection crosses a thread boundary.
            if method=="mcpServer/tool/call" and self.listener is not None:
                sel.register(self.listener,selectors.EVENT_READ,"broker")
            while time.monotonic()<end:
                if b"\n" in self.pending:
                    line,self.pending=self.pending.split(b"\n",1)
                    self.messages+=1;require(self.messages<=MAX_MESSAGES)
                    value=response(line,sequence)
                    if value is not None:return value
                    continue
                for key,_ in sel.select(max(0,end-time.monotonic())):
                    if key.data=="broker":
                        require(self.receive is not None)
                        self.receive(mode,end)
                        continue
                    raw=os.read(key.fd,8192)
                    if not raw:
                        if key.data=="err":sel.unregister(key.fileobj);continue
                        raise service.Held("Protected recipient pipe held.")
                    self.total+=len(raw);require(self.total<=MAX_TOTAL)
                    if key.data=="err":
                        # Never persist or expose stderr, including unexpected
                        # vendor startup/auth output. Bound total consumption.
                        self.stderr+=len(raw);require(self.stderr<=MAX_FRAME)
                    else:
                        self.pending+=raw;require(len(self.pending)<=MAX_FRAME)
        raise service.Held("Protected recipient pipe held.")

    def finish(self,deadline):
        # Only ordinary EOF, bounded exact informational notifications and
        # zero launcher exit can qualify. No forced process stop counts.
        self.process.stdin.close()
        def drain_pending():
            while b"\n" in self.pending:
                line,self.pending=self.pending.split(b"\n",1)
                self.messages+=1;require(self.messages<=MAX_MESSAGES)
                require(response(line,-1) is None)
        drain_pending()
        with selectors.DefaultSelector() as sel:
            sel.register(self.process.stdout,selectors.EVENT_READ,"out")
            sel.register(self.process.stderr,selectors.EVENT_READ,"err")
            while sel.get_map() and time.monotonic()<deadline:
                for key,_ in sel.select(max(0,deadline-time.monotonic())):
                    raw=os.read(key.fd,8192)
                    if not raw:sel.unregister(key.fileobj);continue
                    self.total+=len(raw);require(self.total<=MAX_TOTAL)
                    if key.data=="err":
                        self.stderr+=len(raw);require(self.stderr<=MAX_FRAME)
                    else:
                        self.pending+=raw;require(len(self.pending)<=MAX_FRAME)
                        drain_pending()
            require(not sel.get_map() and not self.pending)
        require(self.process.wait(timeout=max(.01,deadline-time.monotonic()))==0)
        return True


def proc_start_parent(pid):
    raw=isolation.proc_text(Path("/proc")/str(pid)/"stat")
    tail=raw[raw.rfind(")")+2:].split()
    require(len(tail)>=20 and tail[0] not in ("Z","X"))
    return int(tail[19]),int(tail[1])


def service_state():
    raw=subprocess.run(["/usr/bin/systemctl","show",service.UNIT,
        "--property=MainPID,ActiveState,ControlGroup,InvocationID"],env=ENV,stdin=subprocess.DEVNULL,
        capture_output=True,check=True,timeout=3).stdout
    require(0<len(raw)<=1024)
    return service_projection(raw)


def service_projection(raw):
    try:
        items={}
        for line in raw.decode("ascii").splitlines():
            key,value=line.split("=",1);require(key not in items);items[key]=value
        require(set(items)=={"MainPID","ActiveState","ControlGroup","InvocationID"}
                and re.fullmatch(r"[1-9][0-9]{0,9}",items["MainPID"])
                and int(items["MainPID"])>1 and items["ActiveState"]=="active"
                and items["ControlGroup"]==isolation.CGROUP
                and re.fullmatch(r"[a-f0-9]{32}",items["InvocationID"])
                and items["InvocationID"]!="0"*32)
        return int(items["MainPID"]),items["InvocationID"]
    except (ValueError,UnicodeError):raise service.Held("Protected recipient service identity held.") from None


class ServicePin:
    """Future exact stock unit incarnation and executable; no PID from IPC."""
    def __init__(self,pins):
        require(SUPERVISOR_REVIEWED is True)
        self.objects={name:isolation.Pin(*value) for name,value in pins.items()}
        self.pid,self.invocation=service_state()
        self.fd=os.pidfd_open(self.pid);self.helper_fd=None
        try:
            self.group=terminal.group_pin()
            self.start,_=proc_start_parent(self.pid)
            self.exe=isolation.pin((service.ROOT/"opt/productbrain/codex").stat())
            self.check()
            require(isolation.capture(self.pid,service.UID,service.UID,self.objects)
                    =={"state":"synthetic_isolation_projection_validated","qualifies_recipient":False,"qualifies_product":False})
        except BaseException:
            self.close();raise

    def close(self):
        if self.helper_fd is not None:os.close(self.helper_fd);self.helper_fd=None
        if self.fd is not None:os.close(self.fd);self.fd=None

    def check(self):
        require(self.fd is not None and not select.select([self.fd],[],[],0)[0]
                and service_state()==(self.pid,self.invocation)
                and proc_start_parent(self.pid)[0]==self.start
                and isolation.pin((Path("/proc")/str(self.pid)/"exe").stat())==self.exe
                and isolation.cgroup_exact(isolation.proc_text(Path("/proc")/str(self.pid)/"cgroup")))


def checked_peer(sock,pinned):
    """SO_PEERCRED establishes candidate; SCM_CREDENTIALS is checked by Peer.

    Same checked PID/start/exe, immediate child of exact unit MainPID, exact
    stock cgroup and namespace/root pins before each grant/fetch/release.
    """
    require(SUPERVISOR_REVIEWED is True)
    from scripts.protected_recipient_authority import Peer, ExpectedPeer, identity, Denied
    pid,uid,gid=CREDS.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CREDS.size))
    require(uid==gid==service.UID and pid>1 and pid!=pinned.pid)
    pinned.check()
    helper_exe=isolation.pin(Path("/usr/bin/python3").stat())
    exact=identity(pid)
    require(isolation.Pin(exact[1],exact[2],stat.S_IFREG)==helper_exe)
    class BoundPeer(Peer):
        def check(self):
            try:
                super().check();pinned.check()
                require(proc_start_parent(pid)==(exact[0],pinned.pid))
                require(isolation.capture(pid,uid,gid,pinned.objects)
                        =={"state":"synthetic_isolation_projection_validated","qualifies_recipient":False,"qualifies_product":False})
                super().check()
            except (service.Held,OSError,ValueError,IndexError,subprocess.SubprocessError):
                raise Denied() from None
    return BoundPeer(sock,ExpectedPeer(pid,uid,gid,exact))


def one_read(sock,pinned,db,mode,deadline):
    """One exact synthetic scenario, real GrantStore, no ordinary issuance."""
    require(SUPERVISOR_REVIEWED is True and mode in MODES)
    from scripts.protected_recipient_authority import SyntheticAuthority,Denied,boot_seconds
    peer=checked_peer(sock,pinned);fetches=0
    try:
        require(pinned.helper_fd is None and peer.pidfd is not None)
        pinned.helper_fd=os.dup(peer.pidfd)
        require(select.select([sock],[],[],min(2,max(0,deadline-time.monotonic())))[0])
        request=peer.receive()
        # Authorization is based on exact root-pinned unit incarnation and
        # private grant, not process-supplied name/token or requested scope.
        authority=SyntheticAuthority(db,pinned.invocation,"synthetic-protected-recipient",
                                     "product",REF,peer)
        authority.issue_synthetic(3 if mode=="expired" else 10)
        def fetch(product,reference):
            nonlocal fetches
            require((product,reference)==("product",REF));fetches+=1
            return {"reference":REF,"bytes":base64.b64encode(PASSAGE.encode()).decode("ascii")}
        delivered=False
        expected_request={"operation":"read_evidence","product":"product",
                          "reference":FOREIGN if mode=="wrong_scope" else REF,
                          "fields":["bytes","reference"]}
        require(request==expected_request)
        def denied(call):
            try:call()
            except Denied:return
            raise service.Held("Expected exact authority denial absent.")
        if mode=="wrong_scope":
            denied(lambda:authority.prepare(request))
        else:
            # An earlier identity/authority failure cannot masquerade as a
            # successful revocation or expiry test. Require actual lease.
            lease=authority.prepare(request)
            if mode=="queued_revoke":
                authority.revoke()
                denied(lambda:authority.fetch(lease,fetch))
            elif mode=="expired":
                while boot_seconds()<lease.expires and time.monotonic()<deadline:time.sleep(.02)
                require(boot_seconds()>=lease.expires)
                denied(lambda:authority.fetch(lease,fetch))
            else:
                result=authority.fetch(lease,fetch)
                if mode=="inflight_revoke":
                    authority.revoke()
                    denied(lambda:authority.deliver(lease,result))
                else:
                    authority.deliver(lease,result);delivered=True
        require(delivered==(mode=="positive") and fetches==(1 if mode in ("positive","inflight_revoke") else 0))
        return {"delivered":delivered,"fetches":fetches,"mode":mode}
    finally:peer.close()


def run(root_receipt,listener,mode):
    """Disabled future one-shot supervisor; root/socket prepared separately.

    Full actual service stop, root cleanup, owner denial witnesses and real
    MCP output are still held. No entrypoint calls this function.
    """
    require(SUPERVISOR_REVIEWED is True)
    service.stock_guest_guard()
    require(type(root_receipt) is dict and root_receipt.get("state")=="synthetic_root_prepared"
            and root_receipt.get("qualifies_recipient") is False and root_receipt.get("qualifies_product") is False
            and set(root_receipt.get("pins",{}))=={"/","/usr","/data",str(service.INNER_BROKER),str(service.CONFIG)}
            and mode in MODES)
    require(listener.family==socket.AF_UNIX and listener.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET
            and listener.getsockname()==str(service.BROKER)
            and listener.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)==1)
    # This contract independently hard refuses while stock service unreviewed.
    argv=service.qualified_launch_argv()
    require(argv==service.fixed_launch_argv() and terminal.verify_unit_absent())
    process=None;pinned=None;launcher_fd=None;normal=False;records=[];db=sqlite3.connect(":memory:",isolation_level=None)
    try:
        process=subprocess.Popen(argv,env=ENV,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 start_new_session=True,close_fds=True)
        launcher_fd=os.pidfd_open(process.pid)
        deadline=time.monotonic()+35
        def receive(current,end):
            require(not records and current==mode and pinned is not None)
            client,_=listener.accept()
            with client:records.append(one_read(client,pinned,db,current,end))
        pipe=FixedPipe(process,deadline,listener,receive)
        init=pipe.exchange("initialize",1)
        require(type(init.get("userAgent")) is str and re.search(r"\b0\.172\.0(?:-alpha\.2)?\b",init["userAgent"]))
        pinned=ServicePin(root_receipt["pins"])
        pipe.exchange("initialized",2)
        thread=pipe.exchange("thread/start",3).get("thread")
        require(type(thread) is dict)
        result=pipe.exchange("mcpServer/tool/call",4,thread.get("id"),mode)
        require(len(records)==1 and tool_result(result,mode))
        end=time.monotonic()+8
        require(pipe.finish(end))
        require(pinned.helper_fd is not None)
        terminal.wait_pidfds((launcher_fd,pinned.fd,pinned.helper_fd),end)
        require(terminal.verify_unit(pinned.invocation) and terminal.group_terminal(pinned.group))
        require(terminal.cleanup_root(root_receipt,listener))
        normal=True
        cleanup=terminal.terminal_receipt(launcher_code=process.returncode,launcher_terminal=True,
             main_terminal=True,helper_terminal=True,forced=False,unit_inactive=True,cgroup_terminal=True,
             root_removed=True,socket_removed=True)
        return {"state":"synthetic_recipient_scenario_observed","mode":mode,"read":records[0],
                "terminal":cleanup,"qualifies_recipient":False,"qualifies_product":False}
    finally:
        try:
            if process is not None and not normal:
                # A forced cleanup never yields a terminal receipt. Stop
                # only the exact still-live observed unit incarnation. If
                # identity is unknown/replaced, the dedicated guest must be
                # disposed; never stop a service solely by reused name.
                try:
                    if pinned is not None:
                        pinned.check()
                        subprocess.run(["/usr/bin/systemctl","stop",service.UNIT],env=ENV,
                            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            check=True,timeout=4)
                finally:
                    if process.poll() is None and launcher_fd is not None:
                        import signal
                        if not select.select([launcher_fd],[],[],0)[0]:
                            signal.pidfd_send_signal(launcher_fd,signal.SIGKILL)
                        process.wait(timeout=3)
        finally:
            try:
                if process is not None:
                    for stream in (process.stdin,process.stdout,process.stderr):stream.close()
                if pinned is not None:pinned.close()
                if launcher_fd is not None:os.close(launcher_fd)
            finally:db.close()
