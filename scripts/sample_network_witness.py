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
# Hosted trace from the real WebKit sample exceeded the former 8 MiB
# whole-file limit. Read every record with bounded memory instead, while
# preserving a finite evidence budget. No truncated trace can qualify.
_MAX_TRACE_BYTES = 128 * 1024 * 1024
_MAX_RECORD_BYTES = 128 * 1024
_MAX_PROCESSES = 4096


class _TraceLimit(ValueError):
    pass


def _lines(stream):
    total = 0
    while True:
        raw = stream.readline(_MAX_RECORD_BYTES + 1)
        if not raw:
            return
        total += len(raw)
        if total > _MAX_TRACE_BYTES or len(raw) > _MAX_RECORD_BYTES:
            raise _TraceLimit
        if not raw.endswith(b"\n"):
            raise _TraceLimit
        yield raw[:-1].decode("ascii", errors="strict")


def wrapped(trace: Path, command):
    return [*_PREFIX, str(trace), *command]


def _records(lines, root_pid, visit):
    """Parse the narrow strace text format; incomplete processes fail closed."""
    pending = {}
    observed = set()
    exits = {}
    root_observed = False
    for entry in lines:
        line = re.fullmatch(r"\s*(\d+)\s+(.+)", entry)
        if line is None:
            return None
        pid, body = int(line[1]), line[2]
        if pid in exits:
            return None
        observed.add(pid)
        if len(observed) > _MAX_PROCESSES:
            raise _TraceLimit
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
        call = re.fullmatch(r"(\w+)\((.*)\)\s+=\s+([^?].*)",body)
        if call is None:
            return None
        visit(call[1],call[2],call[3])
        root_observed |= pid==root_pid
    if pending or not root_observed or root_pid not in exits or exits[root_pid]!="0" or observed!=set(exits):
        return None
    return True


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


def _private_bus(address, *, accessibility_runtime=None):
    # The disposable dbus-run-session and accessibility bus each expose one
    # local endpoint, not an address list, outside broker, or TCP tunnel.
    match = re.fullmatch(r"unix:(path|abstract)=(/[^,;]+)(?:,guid=[a-f0-9]{32})?", address)
    if match is None:
        raise ValueError("Not a single local test bus")
    path = match[2]
    if re.fullmatch(r"[/][A-Za-z0-9_./-]+", path) is None:
        # dbus escapes spaces in the intentionally space-bearing disposable
        # runtime. Permit only this encoding and the exact accessibility bus
        # location under that runtime; never decode arbitrary URI escapes.
        if (accessibility_runtime is None or match[1] != "path" or
                re.fullmatch(r"/(?:[A-Za-z0-9_./-]|%20)+", path) is None):
            raise ValueError("Not a single local test bus")
        path = path.replace("%20", " ")
        scope = str(accessibility_runtime / "at-spi")
        if re.fullmatch(re.escape(scope) + r"/bus(?:_[0-9]+)?", path) is None:
            raise ValueError("Not the private accessibility runtime endpoint")
    return ("@" if match[1]=="abstract" else "")+path


def private_unix_destinations(runtime):
    display = re.fullmatch(r":([0-9]+)(?:\.0)?",os.environ.get("DISPLAY",""))
    if display is None:
        raise ValueError("Not a local X11 test display")
    x11 = "/tmp/.X11-unix/X"+display[1]
    try:
        session = _private_bus(os.environ.get("DBUS_SESSION_BUS_ADDRESS",""))
    except ValueError:
        raise ValueError("private-session-address") from None
    try:
        reply = subprocess.run(("/usr/bin/gdbus","call","--session","--dest","org.a11y.Bus",
                            "--object-path","/org/a11y/bus","--method","org.a11y.Bus.GetAddress"),
                           check=True,capture_output=True,text=True,timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise ValueError("private-accessibility-query") from None
    try:
        bus = ast.literal_eval(reply)
    except (ValueError, SyntaxError):
        raise ValueError("private-accessibility-response") from None
    if not isinstance(bus,tuple) or len(bus)!=1 or not isinstance(bus[0],str):
        raise ValueError("private-accessibility-response")
    try:
        accessibility = _private_bus(bus[0], accessibility_runtime=runtime)
    except ValueError:
        raise ValueError("private-accessibility-address") from None
    return frozenset((x11,"@"+x11,session,accessibility)),str(runtime/"productbrain")


def _classify_unknown_absolute(path,owner_dir):
    """Fixed diagnostic categories, never an extension of the allowlist."""
    exact = {
        "/var/run/nscd/socket": "nscd", "/run/nscd/socket": "nscd",
        "/var/run/avahi-daemon/socket": "avahi", "/run/avahi-daemon/socket": "avahi",
        "/run/systemd/resolve/io.systemd.Resolve": "system_resolver",
        "/run/systemd/journal/socket": "system_journal",
        "/run/systemd/journal/dev-log": "system_journal",
        "/dev/log": "system_journal", "/run/cups/cups.sock": "cups",
        "/var/run/cups/cups.sock": "cups",
        "/run/udev/control": "udev", "/run/userdb/io.systemd.NameServiceSwitch": "userdb",
    }
    if path in exact:
        return exact[path]
    names = {
        "pulse/native": "pulse", "pipewire-0": "pipewire",
        "dconf/user": "dconf", "bus": "session_bus",
    }
    runtime = str(Path(owner_dir).parent)
    for suffix, category in names.items():
        if (path == runtime + "/" + suffix or
                re.fullmatch(r"/run/user/[0-9]+/" + re.escape(suffix), path)):
            return category
    if re.fullmatch(r"/tmp/\.X11-unix/X[0-9]+", path):
        return "other_x11"
    if re.fullmatch(re.escape(runtime) + r"/at-spi/bus(?:_[0-9]+)?",path):
        return "other_accessibility"
    if path.startswith(runtime + "/"):
        return "other_disposable_runtime"
    if path.startswith("/run/user/"):
        return "other_user_runtime"
    if path.startswith(("/run/", "/var/run/")):
        return "other_system_runtime"
    if path.startswith("/tmp/"):
        return "other_tmp"
    return "unrecognized_absolute"


def _outcome(result):
    if re.match(r"^[0-9]+(?:\s|$)", result):
        return "completed"
    for code, label in (("ENOENT","missing"),("ECONNREFUSED","refused"),
                        ("EINPROGRESS","in_progress"),("EACCES","permission_denied"),
                        ("EPERM","permission_denied"),("ENOTSOCK","not_socket")):
        if re.match(r"^-1 " + code + r"(?:\s|$)", result):
            return label
    return "failed_other" if result.startswith("-1 ") else "unclassified"


def _local_unix_failure(name,args,destinations,*,details=False):
    """Fixed reason labels only; never disclose a path, address, or payload."""
    if name not in {"connect","sendto","sendmsg","sendmmsg"}:
        return None
    addresses = list(re.finditer(r"\bsa_family\s*=\s*(?:AF_UNIX|AF_LOCAL)\b",args))
    local, owner_dir = destinations
    for address in addresses:
        tail = args[address.end():]
        # Preserve the exact original acceptance expression.  Diagnostics
        # classify a rejection but must not supply an alternate parser.
        bound = re.match(r'\s*,\s*sun_path=(@?)"([^"\\]+)"\s*}',tail)
        if bound is None:
            candidate = re.match(r'\s*,\s*sun_path=(@?)"((?:[^"\\]|\\.)*)"',tail)
            if candidate is None:
                kind = "opaque_path" if re.match(r'\s*,\s*sun_path=',tail) else "missing_path"
            elif not candidate[2]:
                kind = "empty_path"
            elif re.match(r'\s*\.\.\.',tail[candidate.end():]):
                kind = "truncated_path"
            elif "\\" in candidate[2]:
                kind = "escaped_path"
            else:
                kind = "unrecognized_address_shape"
        else:
            path = bound[1]+bound[2]
            if path in local or re.fullmatch(re.escape(owner_dir)+r"/[a-f0-9]{32}\.sock",path):
                continue
            if path.startswith(owner_dir + "/"):
                kind = "unrecognized_owner_endpoint"
            elif path in {"/run/dbus/system_bus_socket", "/var/run/dbus/system_bus_socket"}:
                kind = "system_bus"
            elif path.startswith("@"):
                kind = "unrecognized_abstract"
            elif path.startswith("/"):
                kind = _classify_unknown_absolute(path,owner_dir) if details else "unrecognized_absolute"
            else:
                kind = "unrecognized_relative"
        return "unapproved_or_opaque_local_destination:"+name+":"+kind
    return None


def failure_category(trace: Path, pid: int, *, positive=False, destinations=None, details=False):
    """Bounded reason only; never expose any raw syscall arguments or path."""
    families = set()
    first_failure = None
    control_seen = False
    diagnostic = set()
    # Orthogonal report only, never a condition that can override strict
    # destination rejection. Continue checking families after the first
    # rejected address so a later direct attempt is not hidden.
    direct_ip_seen = False
    family_uncertain = False
    io_uring_seen = False

    def visit(name,args,result):
        nonlocal first_failure, control_seen, direct_ip_seen, family_uncertain, io_uring_seen
        if positive:
            control_seen |= (name=="connect" and _families(name,args)==["AF_INET"]
                             and 'inet_addr("127.0.0.1")' in args)
            return
        if details and destinations is not None:
            reason = _local_unix_failure(name,args,destinations,details=True)
            if reason is not None and len(diagnostic) < 64:
                diagnostic.add(reason + ":" + _outcome(result))
        if details:
            decoded_detail = _families(name,args)
            direct_ip_seen |= decoded_detail is not None and bool(set(decoded_detail)&{"AF_INET","AF_INET6"})
            family_uncertain |= decoded_detail is None or (decoded_detail is not None and
                    bool(set(decoded_detail)-_ALLOWED-{"AF_INET","AF_INET6"}))
            io_uring_seen |= name.startswith("io_uring_")
        if first_failure is not None:
            return
        if name.startswith("io_uring_"):
            first_failure = "io_uring_attempt"
            return
        decoded = _families(name,args)
        if decoded is None:
            first_failure = "opaque_address"
            return
        if not set(decoded)<=_ALLOWED:
            kind = "direct_ip_family" if set(decoded)&{"AF_INET","AF_INET6"} else "unapproved_family"
            phase = name if name in {"socket","socketpair","bind","connect","sendto","sendmsg","sendmmsg"} else "other"
            first_failure = kind+":"+phase
            return
        if destinations is not None:
            first_failure = _local_unix_failure(name,args,destinations)
            if first_failure is not None:
                return
        families.update(decoded)

    try:
        if trace.stat().st_size > _MAX_TRACE_BYTES:
            return "trace_too_large"
        with trace.open("rb") as stream:
            complete = _records(_lines(stream),pid,visit)
    except _TraceLimit:
        return "trace_incomplete_or_exceeds_limits"
    except (OSError, UnicodeError):
        return "trace_missing_or_unreadable"
    if not complete:
        return "incomplete_or_unrecognized_process_records"
    if positive:
        return "pass" if control_seen else "positive_control_not_observed"
    if first_failure is not None:
        if not details:
            return first_failure
        # "not_observed" describes this complete parsed syscall trace only,
        # not a claim about an untraced local broker or provider activity.
        family = "attempt_observed" if direct_ip_seen else (
            "indeterminate" if family_uncertain or io_uring_seen else "not_observed")
        return (first_failure + ("; observed=" + ",".join(sorted(diagnostic)) if diagnostic else "")
                + "; direct_ip_family=" + family
                + "; opaque_or_other_family=" + ("observed" if family_uncertain else "not_observed")
                + "; io_uring=" + ("observed" if io_uring_seen else "not_observed"))
    return "pass" if "AF_UNIX" in families else "private_unix_not_observed"


def inspect(trace: Path, pid: int, *, positive=False, destinations=None):
    """Require complete process records; missing or unclassified is no pass."""
    return failure_category(trace,pid,positive=positive,destinations=destinations)=="pass"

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
