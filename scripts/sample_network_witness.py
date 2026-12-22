"""Optional hosted Linux direct-egress witness; not a provider integration test."""
from pathlib import Path
import re
import ast
import os
import subprocess
import sys
import time

_PREFIX = ("/usr/bin/strace", "-D", "-f", "-s", "256", "-e",
           "trace=%network,io_uring_setup,io_uring_enter", "-o")
_ALLOWED = {"AF_UNIX", "AF_LOCAL", "AF_NETLINK", "AF_UNSPEC"}


def wrapped(trace: Path, command):
    return [*_PREFIX, str(trace), *command]


def _records(log, root_pid):
    """Parse the narrow strace text format; incomplete processes fail closed."""
    pending = {}
    observed = set()
    exits = {}
    calls = []
    root_observed = False
    if not log.endswith("\n"):
        return None
    for entry in log.splitlines():
        line = re.fullmatch(r"\s*(\d+)\s+(.+)", entry)
        if line is None:
            return None
        pid, body = int(line[1]), line[2]
        if pid in exits:
            return None
        observed.add(pid)
        if re.fullmatch(r"--- SIG[A-Z0-9]+ \{.*\} ---", body):
            continue
        exit_line = re.fullmatch(r"\+\+\+ (exited with (\d+)|killed by SIG[A-Z0-9]+(?: \(core dumped\))?) \+\+\+",body)
        if exit_line:
            if pid in pending:
                return None
            exits[pid] = exit_line[2]
            continue
        resumed = re.fullmatch(r"<\.\.\. (\w+) resumed>(.*)",body)
        if resumed:
            prior = pending.pop(pid,None)
            if prior is None or prior[0]!=resumed[1]:
                return None
            body = prior[1]+resumed[2]
        elif body.endswith("<unfinished ...>"):
            started = re.match(r"(\w+)\(",body)
            if pid in pending or started is None:
                return None
            pending[pid]=(started[1],body.removesuffix("<unfinished ...>"))
            continue
        elif pid in pending:
            return None
        call = re.fullmatch(r"(\w+)\((.*)\)\s+=\s+[^?].*",body)
        if call is None:
            return None
        calls.append((call[1],call[2]))
        root_observed |= pid==root_pid
    if pending or not root_observed or root_pid not in exits or exits[root_pid]!="0" or observed!=set(exits):
        return None
    return calls


def _families(name, args):
    """Return fully decoded families, or None if the address was opaque."""
    result = []
    if name in {"socket","socketpair"}:
        family = re.match(r"(AF_\w+)\s*,",args)
        if family is None:
            return None
        result.append(family[1])
    # Match every occurrence so an unmatched or numeric family cannot hide
    # behind another valid family elsewhere in the same trace.
    for item in re.finditer(r"\bsa_family\s*=",args):
        family = re.match(r"\s*(AF_\w+)\s*[,}]",args[item.end():])
        if family is None:
            return None
        result.append(family[1])
    if name in {"connect","bind"} and not result:
        return None
    if name=="sendto" and not result and not re.search(r",\s*NULL,\s*0\s*$",args):
        return None
    if name in {"sendmsg","sendmmsg"}:
        names = list(re.finditer(r"\bmsg_name\s*=",args))
        if not names or any(re.match(r"\s*(?:NULL\s*[,}]|\{\s*sa_family\s*=)",args[item.end():]) is None
                            for item in names):
            return None
    if name in {"connect","bind","sendto","sendmsg","sendmmsg"} and ("{..." in args or "[..." in args):
        return None
    return result


def _private_bus(address):
    # The disposable dbus-run-session and accessibility bus each expose one
    # local endpoint, not an address list, outside broker, or TCP tunnel.
    match = re.fullmatch(r"unix:(path|abstract)=([/][A-Za-z0-9_./-]+)(?:,guid=[a-f0-9]{32})?", address)
    if match is None:
        raise ValueError("Not a single local test bus")
    return ("@" if match[1]=="abstract" else "")+match[2]


def private_unix_destinations(runtime):
    display = re.fullmatch(r":([0-9]+)(?:\.0)?",os.environ.get("DISPLAY",""))
    if display is None:
        raise ValueError("Not a local X11 test display")
    x11 = "/tmp/.X11-unix/X"+display[1]
    session = _private_bus(os.environ.get("DBUS_SESSION_BUS_ADDRESS",""))
    reply = subprocess.run(("/usr/bin/gdbus","call","--session","--dest","org.a11y.Bus",
                            "--object-path","/org/a11y/bus","--method","org.a11y.Bus.GetAddress"),
                           check=True,capture_output=True,text=True,timeout=5).stdout.strip()
    bus = ast.literal_eval(reply)
    if not isinstance(bus,tuple) or len(bus)!=1 or not isinstance(bus[0],str):
        raise ValueError("No exact local accessibility bus")
    return frozenset((x11,"@"+x11,session,_private_bus(bus[0]))),str(runtime/"productbrain")


def _local_unix_only(name,args,destinations):
    if name not in {"connect","sendto","sendmsg","sendmmsg"}:
        return True
    addresses = list(re.finditer(r"\bsa_family\s*=\s*(?:AF_UNIX|AF_LOCAL)\b",args))
    local, owner_dir = destinations
    for address in addresses:
        bound = re.match(r'\s*,\s*sun_path=(@?)"([^"\\]+)"\s*}',args[address.end():])
        if bound is None:
            return False
        path = bound[1]+bound[2]
        if path not in local and re.fullmatch(re.escape(owner_dir)+r"/[a-f0-9]{32}\.sock",path) is None:
            return False
    return True


def inspect(trace: Path, pid: int, *, positive=False, destinations=None):
    """Require complete process records; missing or unclassified is no pass."""
    try:
        if trace.stat().st_size > 8 * 1024 * 1024:
            return False
        log = trace.read_text("ascii", errors="strict")
    except (OSError,UnicodeError):
        return False
    calls = _records(log,pid)
    if calls is None:
        return False
    if positive:
        # Deliberately disconnected, isolated loopback only. Confirm an
        # actual attempted connect was recorded even if it was refused.
        return any(name=="connect" and _families(name,args)==["AF_INET"]
                   and 'inet_addr("127.0.0.1")' in args for name,args in calls)
    families=set()
    for name,args in calls:
        if name.startswith("io_uring_"):
            return False
        decoded = _families(name,args)
        if decoded is None or not set(decoded)<=_ALLOWED:
            return False
        if destinations is not None and not _local_unix_only(name,args,destinations):
            return False
        families.update(decoded)
    return "AF_UNIX" in families


def wait_trace(trace, pid, *, positive=False, destinations=None):
    until = time.monotonic() + 3
    while time.monotonic() < until:
        if inspect(trace,pid,positive=positive,destinations=destinations):
            return True
        time.sleep(0.03)
    return False


def positive_control(trace):
    program = ("import socket; s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);"
               "s.settimeout(.15); s.connect_ex(('127.0.0.1',1)); s.close()")
    try:
        with subprocess.Popen(wrapped(trace,[sys.executable,"-c",program]),
                              stdin=subprocess.DEVNULL, close_fds=True) as process:
            return process.wait(timeout=5)==0 and wait_trace(trace,process.pid,positive=True)
    except (OSError, subprocess.TimeoutExpired):
        return False
