"""Finite guest-only FD correlation for the two real synthetic D-Bus canaries.

No whole-broker, kernel loss, deferred delegation or product acceptance claim.
Observe only the exact private controller and its descendants.
"""
import json
import os
from pathlib import Path
try:
    from broker_dispatch_control import STAGES as CONTROL_STAGES, SERVICE_STAGES as CONTROL_SERVICE_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.broker_dispatch_control import STAGES as CONTROL_STAGES, SERVICE_STAGES as CONTROL_SERVICE_STAGES
import re
import resource
import stat
import subprocess
import tempfile

CAP=256*1024
MAX_FILES=16
TOTAL=2*1024*1024
TRACE_SYSCALLS=("socket,socketpair,connect,accept,accept4,sendmsg,recvmsg,sendmmsg,recvmmsg,"
                "dup,dup2,dup3,fcntl,close,write,execve,execveat,clone,clone3,fork,vfork,exit,exit_group")
CORRELATION_STAGES=frozenset(("fd_frame","fd_ascii","fd_line_bound","fd_resume","fd_terminal",
    "fd_role_inventory","fd_role_terminal","fd_lineage","fd_failed_rights","fd_return_shape",
    "fd_mmsg","fd_truncated","fd_control_count","fd_control_unknown","fd_stream_annotation",
    "fd_zero_fields","fd_zero_shape","fd_zero_lengths","fd_zero_flags","fd_rights_shape","fd_nonpositive","fd_unexpected_object","fd_monitor_copy",
    "fd_monitor_close","fd_monitor_use","fd_monitor_fcntl","fd_monitor_duplicate","fd_monitor_unannotated","fd_unexpected_rights","fd_leg_count","fd_service_write_count","fd_leg_roles","fd_reciprocal"))
STAGES=frozenset(("guest_guard","stock_tool","trace_run","private_receipt","trace_inventory","fd_correlation","cleanup","unknown"))|CORRELATION_STAGES|frozenset("control_"+stage for stage in CONTROL_STAGES)
CONTROL={"state":"synthetic_dispatch_controls_observed","control_calls":2,"control_replies":2,"fd_adoptions":2,
         "service_pidfd_terminal":True,"omission_refused":True,"incarnation_mismatch_refused":True,
         "whole_broker_loss_accounted":False,"delegated_kernel_observed":False,"qualifies_product":False}
OBJ=r'([0-9]+)<UNIX:\[([1-9][0-9]*)->([1-9][0-9]*)\]>'
STREAM=r'[0-9]+<UNIX(?:-STREAM)?:\[([1-9][0-9]*)->([1-9][0-9]*)(?:,"?/tmp/pb-dispatch-[A-Za-z0-9_]+/bus"?)?\]>'
RIGHTS=re.compile(r'msg_control=\[\{cmsg_len=20, cmsg_level=SOL_SOCKET, cmsg_type=SCM_RIGHTS, cmsg_data=\['+OBJ+r'\]\}\]')
TRANSFER=re.compile(r'^(sendmsg|recvmsg)\('+STREAM+r', ')
WRITE=re.compile(r'^write\('+OBJ+r', .*?, 20\)\s+=\s+20$')
# Monitor copy may lose peer annotation when the caller closes its socket;
# require exact original adopted inode and exact received local fd number.
MONITOR_CLOSE=re.compile(r'^close\(([0-9]+)<UNIX(?:-STREAM)?:\[([1-9][0-9]*)(?:->([1-9][0-9]*))?\]>\)\s+=\s+0$')
MONITOR_OBJECT=re.compile(r'<UNIX(?:-STREAM)?:\[([1-9][0-9]*)(?:->([1-9][0-9]*))?\]>')
# libdbus _dbus_socket_unpack_or_close_scm_rights explicitly applies
# _dbus_fd_set_close_on_exec to received descriptors, even with
# MSG_CMSG_CLOEXEC. The helper performs F_GETFD then F_SETFD(CLOEXEC).
# No duplicate, shared file status change, read, write or transfer admitted.
MONITOR_FD=r'([0-9]+)<UNIX(?:-STREAM)?:\[([1-9][0-9]*)(?:->([1-9][0-9]*))?\]>'
MONITOR_GETFD=re.compile(r'^fcntl\('+MONITOR_FD+r', F_GETFD\)\s+=\s+(?:0|0x1 \(flags FD_CLOEXEC\))$')
MONITOR_SETFD=re.compile(r'^fcntl\('+MONITOR_FD+r', F_SETFD, FD_CLOEXEC\)\s+=\s+0$')
MONITOR_FD_OP=re.compile(r'^(?:fcntl|close|dup|dup2|dup3|write)\(([0-9]+)(?:<[^>]*>)?(?:,|\))')
MONITOR_DUP_TARGET=re.compile(r'^dup[23]\([0-9]+(?:<[^>]*>)?, ([0-9]+)(?:<[^>]*>)?(?:,|\))')
FORK=re.compile(r'^(?:clone|clone3|fork|vfork)\(.*\)\s+=\s+([1-9][0-9]*)$')
RETURN=re.compile(r'\)\s+=\s+([0-9]+)$')
FAILED_SYSCALL=re.compile(r'\)\s+=\s+-1 [A-Z][A-Z0-9_]+(?: \(.*\))?$')
EMPTY_CONTROL=re.compile(r'msg_control=(?:NULL|\[\]), msg_controllen=0(?:,|\})')
# Exact v6.8 src/msghdr.c: decode_msg_control returns before printing
# msg_control if original control length is zero. print_struct_msghdr
# still emits explicit msg_controllen and msg_flags; tests/recvmsg.c
# demonstrates the shape for both successful sendmsg and recvmsg.
ZERO_IOV=r'\{iov_base="(?:[^"\\]|\\.)*"(?:\.\.\.)?, iov_len=[0-9]+\}'
OMITTED_ZERO_CONTROL=re.compile(
    r'^(sendmsg|recvmsg)\([^\n]*?, \{msg_name=(NULL|\{sa_family=AF_(?:UNIX|NETLINK|INET|INET6)(?:, [^{}]*?)?\}), '
    r'msg_namelen=([0-9]+(?:=>[0-9]+)?), msg_iov=(NULL|\[(?:'+ZERO_IOV+r'(?:, '+ZERO_IOV+r')*)?\]), '
    r'msg_iovlen=([0-9]+), msg_controllen=0, msg_flags=(0|MSG_CMSG_CLOEXEC)\}, ([A-Z0-9_|]+)\)\s+=\s+[0-9]+$')
ZERO_FIELDS=("msg_name","msg_namelen","msg_iov","msg_iovlen","msg_controllen","msg_flags")
ZERO_OUTER_FLAGS=frozenset({"MSG_DONTWAIT","MSG_NOSIGNAL","MSG_CMSG_CLOEXEC"})


def zero_control_stage(line):
    # No inference from absence: require a complete decoded shape, explicit
    # zero control length, exact vector count and known flags. Stock Linux
    # v6.8 net/socket.c recvmsg preserves MSG_CMSG_CLOEXEC in returned
    # msg_flags (lines 2632,2655); allow only that exact paired receive flag.
    # Fixed enums, never raw payload, distinguish future parser holds.
    if ("SCM_RIGHTS" in line or "cmsg_type=" in line or "msg_control=" in line or
            "MSG_TRUNC" in line or "MSG_CTRUNC" in line or
            any(line.count(field+"=")!=1 for field in ZERO_FIELDS)):
        return "fd_zero_fields"
    match=OMITTED_ZERO_CONTROL.fullmatch(line)
    if match is None:return "fd_zero_shape"
    call,name,name_length,iov,iov_length,inner,outer=match.groups()
    if name=="NULL" and any(int(n)!=0 for n in name_length.split("=>")):return "fd_zero_lengths"
    if iov=="NULL":
        if int(iov_length)!=0:return "fd_zero_lengths"
    elif len(re.findall(ZERO_IOV,iov))!=int(iov_length):return "fd_zero_lengths"
    flags=outer.split("|")
    if not (flags==["0"] or (len(flags)==len(set(flags)) and set(flags)<=ZERO_OUTER_FLAGS)):
        return "fd_zero_flags"
    if inner=="MSG_CMSG_CLOEXEC" and (call!="recvmsg" or inner not in flags):
        return "fd_zero_flags"
    return None


def omitted_zero_control(line):
    return zero_control_stage(line) is None

TERMINAL=re.compile(r'^\+\+\+ (?:exited with [0-9]+|killed by SIG[A-Z0-9]+) \+\+\+$')


class Held(ValueError):pass


class CorrelationHeld(Held):
    def __init__(self,stage):
        # Only a fixed enum may cross the guest diagnostic boundary.
        self.stage=stage if stage in CORRELATION_STAGES else "fd_correlation"
        super().__init__(self.stage)


def correlate_require(ok,stage):
    if not ok:raise CorrelationHeld(stage)


class ControlHeld(Held):
    def __init__(self,stage):
        self.stage="control_"+stage if type(stage) is str and stage in CONTROL_STAGES else "private_receipt"
        super().__init__(self.stage)


def require(ok):
    if not ok:raise Held()


def joined_lines(raw):
    correlate_require(type(raw) is bytes and 0<len(raw)<CAP and raw.endswith(b"\n"),"fd_frame")
    output=[];pending=None
    try:decoded=raw.decode("ascii","strict")
    except UnicodeDecodeError:raise CorrelationHeld("fd_ascii") from None
    for line in decoded.splitlines():
        correlate_require(len(line)<=8192,"fd_line_bound")
        if line.endswith("<unfinished ...>"):
            correlate_require(pending is None,"fd_resume")
            name=re.match(r'^([a-z0-9_]+)\(',line)
            correlate_require(name is not None,"fd_resume")
            pending=(name.group(1),line.removesuffix("<unfinished ...>").rstrip())
        elif line.startswith("<... "):
            match=re.match(r'^<\.\.\. ([a-z0-9_]+) resumed>(.*)$',line)
            correlate_require(pending is not None and match is not None and match.group(1)==pending[0],"fd_resume")
            output.append(pending[1]+match.group(2));pending=None
        else:
            correlate_require(pending is None or line.startswith("--- "),"fd_resume")
            output.append(line)
    correlate_require(pending is None and 0<len(output)<10000 and bool(TERMINAL.fullmatch(output[-1]))
            and sum(bool(TERMINAL.fullmatch(line)) for line in output)==1,"fd_terminal")
    return output


def private_receipt(value):
    require(type(value) is dict and set(value)==set(CONTROL)|{"private_trace_receipt"})
    require({k:value[k] for k in CONTROL}==CONTROL and all(type(value[k]) is type(v) for k,v in CONTROL.items()))
    receipt=value["private_trace_receipt"]
    require(type(receipt) is dict and set(receipt)=={"controller_pid","daemon_pid","client_pid","service_pid","objects","monitor_inode"})
    pids=[receipt[name] for name in ("controller_pid","daemon_pid","client_pid","service_pid")]
    require(all(type(pid) is int and pid>1 for pid in pids) and len(set(pids))==4)
    objects=receipt["objects"]
    require(type(objects) is list and len(objects)==2 and all(type(pair) is list and len(pair)==2 and
        all(type(inode) is int and inode>0 for inode in pair) for pair in objects) and len({n for pair in objects for n in pair})==4)
    require(type(receipt["monitor_inode"]) is int and receipt["monitor_inode"]>0 and
            receipt["monitor_inode"] not in {n for pair in objects for n in pair})
    return receipt


def traced_control_result(raw):
    """Strict private receipt or fixed intentional controller hold, no raw."""
    require(type(raw) is bytes and 0<len(raw)<=2048)
    def unique(pairs):
        result={}
        for key,value in pairs:
            require(key not in result);result[key]=value
        return result
    value=json.loads(raw,object_pairs_hook=unique)
    if (type(value) is dict and set(value)=={"state","stage","service_stage"} and value["state"]=="held"
            and type(value["stage"]) is str and value["stage"] in CONTROL_STAGES
            and type(value["service_stage"]) is str and value["service_stage"] in CONTROL_SERVICE_STAGES):
        raise ControlHeld(value["stage"])
    return private_receipt(value)


def correlate(traces,receipt):
    controller,daemon,client,service=(receipt[name] for name in ("controller_pid","daemon_pid","client_pid","service_pid"))
    objects={tuple(pair) for pair in receipt["objects"]}
    monitor_inode=receipt["monitor_inode"]
    correlate_require({controller,daemon,client,service}<=set(traces) and len(traces)<=MAX_FILES,"fd_role_inventory")
    rows={pid:joined_lines(raw) for pid,raw in traces.items()}
    for pid in (controller,client,service):correlate_require(rows[pid][-1]=="+++ exited with 0 +++","fd_role_terminal")
    correlate_require(rows[daemon][-1] in ("+++ exited with 0 +++","+++ killed by SIGTERM +++"),"fd_role_terminal")
    lineage={pid:{int(m.group(1)) for line in lines if (m:=FORK.fullmatch(line))} for pid,lines in rows.items()}
    def descendants(pid):
        seen=set();todo=[pid]
        while todo:
            current=todo.pop()
            if current in seen:continue
            seen.add(current);todo.extend(lineage.get(current,()))
        return seen
    correlate_require(set(rows)==descendants(controller) and service in descendants(daemon) and {client,daemon}<=lineage[controller],"fd_lineage")
    observed={pair:[] for pair in objects};writes={pair:0 for pair in objects}
    monitor_fds={};monitor_closed=set();monitor_fd_flags={}
    for pid,lines in rows.items():
        for line in lines:
            message=re.match(r'^(sendmsg|recvmsg|sendmmsg|recvmmsg)\(',line)
            if message is not None:
                if pid==controller:
                    # The first syscall argument is the connection being
                    # used, not the SCM_RIGHTS payload. Check even failed or
                    # zero-ancillary calls before their early-return paths.
                    first=re.match(r'^(?:sendmsg|recvmsg|sendmmsg|recvmmsg)\(([0-9]+)',line)
                    correlate_require(first is not None,"fd_monitor_use")
                    leading=MONITOR_OBJECT.match(line,first.end())
                    if leading is not None:
                        correlate_require(int(leading.group(1)) not in {n for pair in objects for n in pair},"fd_monitor_use")
                    # An unannotated still-owned copy cannot be treated as
                    # an unrelated connection merely because the decode is missing.
                    if leading is None:
                        correlate_require(int(first.group(1)) not in {n for pair,n in monitor_fds.items() if pair not in monitor_closed},"fd_monitor_use")
                if FAILED_SYSCALL.search(line):
                    correlate_require("SCM_RIGHTS" not in line,"fd_failed_rights")
                    continue
                result=RETURN.search(line)
                correlate_require(result is not None,"fd_return_shape")
                correlate_require(message.group(1) in ("sendmsg","recvmsg"),"fd_mmsg")
                # Do not infer zero unexplained transfers from an undecoded
                # ancillary pointer, array, truncated message or ioctl.
                correlate_require("MSG_TRUNC" not in line and "MSG_CTRUNC" not in line,"fd_truncated")
                if "SCM_RIGHTS" not in line:
                    count=line.count("msg_control=")
                    if count==0:
                        stage=zero_control_stage(line)
                        correlate_require(stage is None,stage)
                    else:
                        correlate_require(count==1,"fd_control_count")
                        correlate_require(EMPTY_CONTROL.search(line) is not None,"fd_control_unknown")
                    continue
                correlate_require(line.count("msg_control=")==1,"fd_control_count")
                operation=TRANSFER.match(line);rights=RIGHTS.search(line)
                correlate_require(operation is not None,"fd_stream_annotation")
                correlate_require(rights is not None and line.count("SCM_RIGHTS")==1 and line.count("cmsg_type=")==1,"fd_rights_shape")
                correlate_require(int(result.group(1))>0,"fd_nonpositive")
                pair=(int(rights.group(2)),int(rights.group(3)))
                correlate_require(pair in observed,"fd_unexpected_object")
                if pid==controller:
                    correlate_require(operation.group(1)=="recvmsg" and int(operation.group(2))==monitor_inode
                                      and pair not in monitor_fds,"fd_monitor_copy")
                    # This is an actual monitor copy, not the service path.
                    monitor_fds[pair]=int(rights.group(1))
                observed[pair].append((pid,operation.group(1),int(operation.group(2)),int(operation.group(3))))
            elif "SCM_RIGHTS" in line:raise CorrelationHeld("fd_unexpected_rights")
            elif pid==controller:
                # Only raw close and the exact protective libdbus CLOEXEC
                # pair are allowed on the original monitor copy. No body
                # decode/FD extraction, duplicate or retransfer is admitted.
                annotations=[(int(m.group(1)),int(m.group(2)) if m.group(2) else None)
                             for m in MONITOR_OBJECT.finditer(line)]
                matched=[pair for pair in objects if any(a==pair[0] for a,b in annotations)]
                active={number for pair,number in monitor_fds.items() if pair not in monitor_closed}
                first=MONITOR_FD_OP.match(line);target=MONITOR_DUP_TARGET.match(line)
                if target is not None and int(target.group(1)) in active:
                    raise CorrelationHeld("fd_monitor_duplicate")
                if not matched:
                    if first is not None and int(first.group(1)) in active:
                        raise CorrelationHeld("fd_monitor_unannotated")
                    continue
                correlate_require(len(matched)==1,"fd_monitor_use")
                pair=matched[0]
                getfd=MONITOR_GETFD.fullmatch(line)
                setfd=MONITOR_SETFD.fullmatch(line)
                close=MONITOR_CLOSE.fullmatch(line)
                if "F_DUPFD" in line or line.startswith(("dup(","dup2(","dup3(")):
                    raise CorrelationHeld("fd_monitor_duplicate")
                shape=getfd or setfd or close
                if shape is None:
                    raise CorrelationHeld("fd_monitor_fcntl" if line.startswith("fcntl(") else "fd_monitor_use")
                correlate_require(pair in monitor_fds and pair not in monitor_closed
                    and int(shape.group(1))==monitor_fds[pair] and int(shape.group(2))==pair[0]
                    and (shape.group(3) is None or int(shape.group(3))==pair[1]),
                    "fd_monitor_close" if close else "fd_monitor_fcntl")
                if getfd:
                    correlate_require(pair not in monitor_fd_flags,"fd_monitor_fcntl")
                    monitor_fd_flags[pair]="get"
                elif setfd:
                    correlate_require(monitor_fd_flags.get(pair)=="get","fd_monitor_fcntl")
                    monitor_fd_flags[pair]="set"
                else:
                    # Implementations can already have CLOEXEC without the
                    # redundant pair, but a partial or failed pair never passes.
                    correlate_require(monitor_fd_flags.get(pair) in (None,"set"),"fd_monitor_fcntl")
                    monitor_closed.add(pair)
            elif pid==service and (match:=WRITE.fullmatch(line)):
                pair=(int(match.group(2)),int(match.group(3)))
                if pair in writes:writes[pair]+=1
    correlate_require(set(monitor_fds)==monitor_closed==objects,"fd_monitor_close")
    for pair,legs in observed.items():
        correlate_require(len(legs)==6,"fd_leg_count")
        correlate_require(writes[pair]==1,"fd_service_write_count")
        def unique_leg(pid,operation):
            found=[(a,b) for role,op,a,b in legs if (role,op)==(pid,operation)]
            correlate_require(len(found)==1,"fd_leg_roles")
            return found[0]
        ingress=unique_leg(client,"sendmsg")
        accepted=unique_leg(daemon,"recvmsg")
        delivered=unique_leg(service,"recvmsg")
        monitor=unique_leg(controller,"recvmsg")
        egress=[(a,b) for role,op,a,b in legs if (role,op)==(daemon,"sendmsg")]
        correlate_require(len(egress)==2 and len(set(egress))==2,"fd_leg_roles")
        correlate_require(ingress==accepted[::-1] and monitor[0]==monitor_inode and
            set(egress)=={delivered[::-1],monitor[::-1]} and
            len({i for edge in (ingress,delivered,monitor) for i in edge})==6,"fd_reciprocal")
    return True


def read_traces(root):
    traces={};total=0
    files=list(root.iterdir());require(0<len(files)<=MAX_FILES)
    for path in files:
        match=re.fullmatch(r"trace\.([1-9][0-9]*)",path.name)
        require(match is not None)
        info=path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1 and
                stat.S_IMODE(info.st_mode)==0o600 and 0<info.st_size<CAP)
        raw=path.read_bytes();require(len(raw)==info.st_size)
        total+=len(raw);require(total<TOTAL)
        traces[int(match.group(1))]=raw
    return traces


def run():
    import broker_dispatch_control as control
    stage="guest_guard"
    try:
        control.guest_only()
        require(os.geteuid()==0 and Path(__file__).resolve()==Path("/run/pb-suspend-preview/broker_fd_causality.py"))
        require(subprocess.run(["/usr/bin/systemd-detect-virt","--vm"],capture_output=True,check=True,timeout=5).stdout.strip()==b"qemu")
        stage="stock_tool"
        tracer=control.trusted("/usr/bin/strace")
        require(subprocess.run(["/usr/bin/dpkg-query","-W","-f="+chr(36)+"{Version}","strace"],capture_output=True,check=True,timeout=5).stdout==b"6.8-0ubuntu2")
        script=Path(control.__file__).resolve(strict=True)
        env={"PATH":"/usr/bin:/bin","HOME":"/tmp","LANG":"C"}
        with tempfile.TemporaryDirectory(prefix="pb-fd-trace-",dir="/tmp") as folder:
            root=Path(folder)
            def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(CAP,CAP));os.umask(0o077)
            stage="trace_run"
            result=subprocess.run([str(tracer),"-ff","-yy","-v","-s","1","--kill-on-exit","-o",str(root/"trace"),
                  "-e","trace="+TRACE_SYSCALLS,"/usr/bin/python3",str(script),"--traced-control"],env=env,cwd=root,
                  stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20,check=True,preexec_fn=cap)
            stage="private_receipt"
            receipt=traced_control_result(result.stdout)
            stage="trace_inventory"
            traces=read_traces(root)
            stage="fd_correlation"
            require(correlate(traces,receipt))
            stage="cleanup"
        return {"state":"finite_fd_causality_observed","objects":2,"legs_per_object":6,"monitor_copies":2,"monitor_closed":True,"service_writes":2,
                "unexplained_fd_transfers":0,"whole_broker_loss_accounted":False,"deferred_after_caller_exit":False,
                "qualifies_product":False}
    except (CorrelationHeld,ControlHeld) as error:
        return {"state":"held","stage":error.stage,"qualifies_product":False}
    except Exception:
        return {"state":"held","stage":stage if stage in STAGES else "unknown","qualifies_product":False}


if __name__=="__main__":print(json.dumps(run(),sort_keys=True),flush=True)
