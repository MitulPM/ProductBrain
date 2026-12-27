"""Separate stock NIC-less guest negative-connect observer calibration.

Not a provider trace. The fixed child only attempts one deliberately refused
loopback connection. Neither raw endpoints nor trace rows leave the guest.
No caller is enabled by this module and import performs no I/O.
"""
import errno
import os
from pathlib import Path
import re
import signal
import socket

if __package__:
    from . import tracefs_calibration as trace
    from . import gui_first_launch_observer as observer
else:
    import tracefs_calibration as trace
    import gui_first_launch_observer as observer

SOURCE=Path("/run/pb-suspend-preview/negative_connect_control.py")
SOCKET=re.compile(r"^sys_socket\(family: 2, type: ([0-9a-f]{1,16}), protocol: 0\)$")
BIND=re.compile(r"^sys_bind\(fd: ([0-9a-f]{1,16}), umyaddr: ([0-9a-f]{1,16}), addrlen: 10\)$")
CONNECT=re.compile(r"^sys_connect\(fd: ([0-9a-f]{1,16}), uservaddr: ([0-9a-f]{1,16}), addrlen: 10\)$")
RESULT=re.compile(r"^sys_(socket|bind|connect) -> 0x([0-9a-f]{1,16})$")
CLOSE=re.compile(r"^sys_close\(fd: ([0-9a-f]{1,16})\)$")
CLOSE_RESULT=re.compile(r"^sys_close -> 0x0$")
EXIT=re.compile(r"^sched_process_exit: comm=.{1,16} pid=([0-9]+) prio=-?[0-9]+$")
TARGETS=("socket","bind","connect")


def require(ok):trace.require(ok,"negative_connect_control_held")


class CleanupHeld(trace.Held):
    """Contaminated trace window or unconfirmed child cleanup: abort GUI."""


PROOF_FIELDS=("socket_returns_bound","connect_denied","child_terminal","trace_header_complete","trace_loss_zero")


def held():
    return {"state":"held","stage":"negative_control_unavailable",**{key:None for key in PROOF_FIELDS},
            "provider_trace_observed":False,"qualifies_product":False}


def validate_result(value):
    require(type(value) is dict and set(value)=={"state","stage","provider_trace_observed","qualifies_product",*PROOF_FIELDS})
    require(value["provider_trace_observed"] is False and value["qualifies_product"] is False)
    if value["state"]=="held":
        require(value==held())
    else:
        require(value["state"]=="denied_loopback_connect_observed" and value["stage"]=="none"
                and all(value[key] is True for key in PROOF_FIELDS))
    return value


def clean_window(instance):
    try:
        require(trace.bounded(instance/"tracing_on").strip()=="0"
                and trace.bounded(instance/"set_event_pid").strip() in ("","no pid"))
    except (trace.Held,OSError,ValueError) as exc:
        raise CleanupHeld("negative control trace cleanup held") from None


def parse(raw,pid):
    """Independently bind socket-return FDs to the one refused syscall."""
    require(type(pid) is int and pid>1)
    counts,tasks=observer.parse_inventory(raw)
    for name,expected in (("socket",2),("bind",1),("connect",1)):
        for part in ("enter","exit"):
            event="sys_"+part+"_"+name
            require(counts[event]==expected and tasks.get((pid,event))==expected)
    require(counts["sched_process_exit"]==1 and tasks.get((pid,"sched_process_exit"))==1)
    # No alternative connection creation or FD mutation between the two
    # returns and attempted connect. The exact fixed child owns both FDs.
    for forbidden in ("socketpair","listen","accept","accept4","dup","dup2","dup3","fcntl","sendto","sendmsg","sendmmsg",
                      "recvfrom","recvmsg","recvmmsg","shutdown","execve","execveat","clone","clone3","fork","vfork",
                      "close_range","io_uring_setup","io_uring_enter","io_uring_register"):
        require(not counts["sys_enter_"+forbidden] and not counts["sys_exit_"+forbidden])
    require(not counts["sched_process_fork"] and not counts["sched_process_exec"])
    stage=0;fds=[];ended=False;closed=[];close_pending=None
    for line in raw.splitlines():
        if not line.strip() or line.startswith("#"):continue
        row=trace.RECORD.match(line);require(row is not None and int(row.group(1))==pid and not ended)
        payload=row.group(2)
        if payload.startswith("sched_process_exit:"):
            match=EXIT.fullmatch(payload)
            require(stage==8 and closed==list(reversed(fds)) and close_pending is None and match is not None and int(match.group(1))==pid)
            ended=True;continue
        if payload.startswith(("sys_close(","sys_close ->","sys_enter_close:","sys_exit_close:")):
            match=CLOSE.fullmatch(payload)
            if match:
                # The initial barrier pipe may close before socket creation;
                # returned socket FDs cannot close/reuse before the refusal.
                require(stage in (0,8) and close_pending is None)
                close_pending=int(match.group(1),16)
                if stage==8:
                    require(len(closed)<2 and close_pending==list(reversed(fds))[len(closed)])
            else:
                require(CLOSE_RESULT.fullmatch(payload) is not None and close_pending is not None)
                if stage==8:closed.append(close_pending)
                close_pending=None
            continue
        require(close_pending is None)
        if not any(payload.startswith(("sys_"+name+"(","sys_"+name+" ->","sys_enter_"+name+":","sys_exit_"+name+":")) for name in TARGETS):
            continue
        if stage in (0,4):
            match=SOCKET.fullmatch(payload)
            # Stock Python creates stream sockets with optional CLOEXEC.
            require(match is not None and int(match.group(1),16) in (socket.SOCK_STREAM,socket.SOCK_STREAM|socket.SOCK_CLOEXEC))
        elif stage in (1,5):
            match=RESULT.fullmatch(payload)
            require(match is not None and match.group(1)=="socket")
            fd=int(match.group(2),16);require(3<=fd<=1024 and fd not in fds);fds.append(fd)
        elif stage in (2,6):
            match=(BIND if stage==2 else CONNECT).fullmatch(payload)
            require(match is not None and int(match.group(1),16)==fds[-1] and int(match.group(2),16)>0)
        elif stage in (3,7):
            match=RESULT.fullmatch(payload);require(match is not None)
            require((match.group(1),int(match.group(2),16))==(("bind",0) if stage==3 else ("connect",(1<<64)-errno.ECONNREFUSED)))
        else:require(False)
        stage+=1
    require(stage==8 and ended and len(fds)==2)
    return {"state":"denied_loopback_connect_observed","stage":"none","socket_returns_bound":True,"connect_denied":True,
            "child_terminal":True,"trace_header_complete":True,"provider_trace_observed":False,"qualifies_product":False}


def child(read_fd):
    try:
        require(os.read(read_fd,1)==b"Y");os.close(read_fd)
        # Keep the bound TCP port reserved but never listen; the only
        # connection destination is this exact loopback sockname. A blocking
        # connect avoids mistaking EINPROGRESS for terminal refusal.
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as occupied:
            occupied.bind(("127.0.0.1",0))
            target=occupied.getsockname();require(target[0]=="127.0.0.1" and 0<target[1]<=65535)
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as attempt:
                try:attempt.connect(target)
                except OSError as exc:require(exc.errno==errno.ECONNREFUSED)
                else:require(False)
        os._exit(0)
    except BaseException:os._exit(2)


def run(instance):
    """Caller-owned tracefs instance; real run only after guest/source guard."""
    trace.guest_guard()
    require(Path(__file__).resolve()==SOURCE)
    instance=Path(instance)
    require(instance.resolve(strict=True)==instance and instance.parent==trace.ROOT/"instances"
            and re.fullmatch(r"pb-b1-gui-[a-f0-9]{16}",instance.name))
    clean_window(instance)
    r,w=os.pipe()
    try:pid=os.fork()
    except BaseException:os.close(r);os.close(w);raise
    if pid==0:
        os.close(w);child(r)
    reaped=False;read_open=True
    try:
        os.close(r);read_open=False
        trace.write(instance,"set_event_pid",str(pid))
        require(trace.bounded(instance/"set_event_pid").split()==[str(pid)])
        before=observer.phase_begin(instance)
        require(os.write(w,b"Y")==1)
        status=trace.wait_child(pid);reaped=True;require(status==0)
        trace.write(instance,"tracing_on","0")
        _,_,raw=observer.read_inventory(instance,before,include_raw=True)
        return validate_result({**parse(raw,pid),"trace_loss_zero":True})
    finally:
        cleanup_failed=False
        # Retain the child as an owned unreaped PID until exact wait. No
        # forced terminal result may qualify a negative control.
        for fd in ((r,w) if read_open else (w,)):
            try:os.close(fd)
            except OSError:cleanup_failed=True
        try:
            trace.write(instance,"tracing_on","0")
            trace.write(instance,"set_event_pid","")
            clean_window(instance)
        except (trace.Held,OSError,ValueError):cleanup_failed=True
        if not reaped:
            try:
                try:os.kill(pid,signal.SIGKILL)
                except ProcessLookupError:pass
                trace.wait_child(pid)
            except (trace.Held,OSError,ValueError):cleanup_failed=True
        if cleanup_failed:
            raise CleanupHeld("negative control cleanup not established") from None
