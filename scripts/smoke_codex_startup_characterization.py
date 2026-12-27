"""Optional hosted-only startup metadata characterization; not confinement.

Caller must use existing native job's already acquired pinned Codex binary and
its disposable network namespace. No raw trace file, agent thread or model.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import tempfile
import time

if __package__:
    from .smoke_linux_host_capability import is_trial, stock, TOOLS
else:
    from smoke_linux_host_capability import is_trial, stock, TOOLS

MAX = 256 * 1024
CALLS = {
    "file": "open openat openat2 access faccessat faccessat2 stat lstat newfstatat statx readlink readlinkat mkdir mkdirat unlink unlinkat rename renameat renameat2 chmod fchmodat getcwd chdir",
    "process": "execve execveat clone clone3 fork vfork wait4 waitid exit exit_group",
    "network": "socket socketpair connect bind listen accept accept4 shutdown sendto recvfrom sendmsg recvmsg sendmmsg recvmmsg getsockname getpeername getsockopt setsockopt",
    "memory": "mmap mprotect munmap mremap madvise brk",
    "runtime": "futex rseq set_tid_address set_robust_list arch_prctl prctl getrandom clock_gettime epoll_create1 epoll_ctl epoll_wait epoll_pwait epoll_pwait2 eventfd2 pipe2",
}
CLASSES = {name: category for category, names in CALLS.items() for name in names.split()}
INIT = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"productbrain-startup-calibration","version":"1"}}}\n'
READY = b'{"jsonrpc":"2.0","method":"initialized"}\n'


def path_class(value, root, binary):
    # Never decode escapes or infer relative paths from a guessed cwd or fd.
    if not value.startswith("/") or "\\" in value or ".." in Path(value).parts:
        return "unresolved"
    p = Path(value)
    if p == binary:
        return "pinned_binary"
    if p.is_relative_to(root):
        return "disposable"
    if any(p.is_relative_to(x) for x in ("/usr/lib", "/lib", "/lib64")):
        return "system_library"
    if p.is_relative_to("/proc"):
        return "proc"
    if p.is_relative_to("/dev"):
        return "device"
    if p.is_relative_to("/etc"):
        return "system_config"
    return "other_absolute"


def summarize(data, root, binary):
    counts = dict.fromkeys((*CALLS, "other", "unparsed", "resumed", "signals_or_exits"), 0)
    paths = dict.fromkeys(("pinned_binary", "disposable", "system_library", "proc", "device", "system_config", "other_absolute", "unresolved"), 0)
    for row in data.decode("ascii", errors="replace").splitlines():
        row = re.sub(r"^\[pid\s+[0-9]+\]\s+", "", row)
        if row.startswith(("--- ", "+++ ")):
            counts["signals_or_exits"] += 1
            continue
        if row.startswith("<... "):
            counts["resumed"] += 1
            continue
        match = re.match(r"([a-z0-9_]+)\(", row)
        if not match:
            counts["unparsed"] += 1
            continue
        category = CLASSES.get(match[1], "other")
        counts[category] += 1
        if category == "file":
            quoted = re.search(r'"([^"\\]*)"(?!\.\.\.)', row)
            paths[path_class(quoted[1], root, binary) if quoted else "unresolved"] += 1
    return {"call_categories": counts, "first_path_classes": paths}


def probe(binary, root):
    profile, project, runtime = (root / name for name in ("profile", "project", "runtime"))
    for directory in (profile, project, runtime):
        directory.mkdir(mode=0o700)
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "HOME": str(profile),
           "CODEX_HOME": str(profile), "TMPDIR": str(runtime), "XDG_RUNTIME_DIR": str(runtime),
           "XDG_CONFIG_HOME": str(profile), "XDG_DATA_HOME": str(profile), "XDG_CACHE_HOME": str(profile)}
    # Raw network and exec arguments are suppressed; no read/write payloads.
    # -f trace goes ONLY to the private bounded stderr pipe, never disk/log.
    command = [str(TOOLS["strace"]), "-f", "-qq", "--kill-on-exit", "-s", "256",
               "-e", "trace=%file,%process,%network,%memory,prctl,futex,rseq,arch_prctl,getrandom,epoll_create1,epoll_ctl,epoll_wait,epoll_pwait,epoll_pwait2,eventfd2,pipe2",
               "-e", "raw=execve,execveat,%network", str(binary), "app-server", "--listen", "stdio://"]
    child = subprocess.Popen(command, cwd=project, env=env, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    trace = bytearray()
    output = bytearray()
    initialized = False
    try:
        child.stdin.write(INIT)
        child.stdin.flush()
        with selectors.DefaultSelector() as sel:
            sel.register(child.stdout, selectors.EVENT_READ, output)
            sel.register(child.stderr, selectors.EVENT_READ, trace)
            deadline = time.monotonic() + 15
            while sel.get_map() and time.monotonic() < deadline:
                for key, _ in sel.select(max(0, deadline-time.monotonic())):
                    chunk = os.read(key.fileobj.fileno(), 8192)
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    key.data.extend(chunk)
                    if len(key.data) > MAX:
                        return {"state": "oversized"}
                if not initialized and b"\n" in output:
                    for row in output.splitlines(keepends=True):
                        if not row.endswith(b"\n"):
                            break
                        reply = json.loads(row)
                        if reply.get("id") == 1:
                            version = reply.get("result", {}).get("userAgent", "")
                            if not isinstance(version, str) or not re.search(r"\b0\.172\.0(?:-alpha\.2)?\b", version):
                                return {"state": "initialize-refused"}
                            child.stdin.write(READY)
                            child.stdin.flush()
                            child.stdin.close()
                            initialized = True
                            break
            if sel.get_map() or child.wait(timeout=1) or not initialized:
                return {"state": "inconclusive"}
        return {"state": "startup-observed", **summarize(trace, root, binary)}
    except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
        return {"state": "inconclusive"}
    finally:
        # Entire dedicated group is terminated even if a child outlives tracer.
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait(timeout=2)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close()


def main():
    if not is_trial(os.environ) or os.environ.get("PB_CODEX_STARTUP_CHARACTERIZATION") != "1" or os.geteuid() == 0:
        raise SystemExit("Optional startup characterization refused outside designated native preview.")
    # Existing native wrapper records its initial namespace before sudo unshare.
    # Merely setting an opt-in flag is not isolation. Require a distinct netns
    # AND no network interface except loopback in the actual child namespace.
    previous = os.environ.get("PB_STARTUP_PARENT_NET", "")
    current = os.readlink("/proc/self/ns/net")
    if (not re.fullmatch(r"net:\[[0-9]+\]", previous) or current == previous
            or {line.split(":", 1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:] if ":" in line} != {"lo"}):
        raise SystemExit("Optional startup characterization requires disposable network namespace.")
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    binary = runner / "productbrain-codex-host/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex"
    expected = os.environ.get("PB_CODEX_STARTUP_SHA256", "")
    info = binary.stat()
    with binary.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if (binary.resolve(strict=True) != binary or binary.stat().st_uid != os.getuid()
            or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not stock(TOOLS["strace"])
            or not re.fullmatch(r"[a-f0-9]{64}", expected)
            or digest != expected):
        raise SystemExit("Optional startup characterization requires exact existing pinned native binary.")
    with tempfile.TemporaryDirectory(prefix="pb-startup-", dir=runner) as folder:
        result = probe(binary, Path(folder))
    print(json.dumps({"kind": "codex-startup-characterization", "qualifies_recipient": False,
                      "qualifies_product": False, "confined": False, "complete_trace": False, **result}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit("Optional startup characterization held.") from None
