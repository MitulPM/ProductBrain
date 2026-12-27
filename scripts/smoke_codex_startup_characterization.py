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

# Bound transient line memory AND total work; no retained raw trace.
TRACE_BYTES = 16 * 1024 * 1024
TRACE_LINES = 100_000
TRACE_LINE = 8192
STDOUT_BYTES = 256 * 1024
STDOUT_LINES = 1024
STDOUT_LINE = 64 * 1024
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


class StreamHeld(ValueError):
    def __init__(self, state):
        self.state = state
        super().__init__("Startup characterization stream held.")


class Frames:
    """Chunk-to-line framing, retaining only one bounded incomplete frame."""
    def __init__(self, label, max_line, max_lines, max_bytes, consume):
        self.label = label
        self.max_line, self.max_lines, self.max_bytes = max_line, max_lines, max_bytes
        self.consume = consume
        self.pending = b""
        self.lines = self.total = 0

    def feed(self, chunk):
        self.total += len(chunk)
        if self.total > self.max_bytes:
            raise StreamHeld(self.label+"-byte-limit")
        # os.read supplies at most 8192 bytes; no retained raw records.
        rows = (self.pending + chunk).split(b"\n")
        self.pending = rows.pop()
        if len(self.pending) > self.max_line:
            raise StreamHeld(self.label+"-line-limit")
        for row in rows:
            if len(row) > self.max_line:
                raise StreamHeld(self.label+"-line-limit")
            self.lines += 1
            if self.lines > self.max_lines:
                raise StreamHeld(self.label+"-record-limit")
            self.consume(row)

    def finish(self):
        if self.pending:
            raise StreamHeld(self.label+"-truncated")


class Trace:
    def __init__(self, root, binary):
        self.root, self.binary = root, binary
        self.counts = dict.fromkeys((*CALLS, "other", "unparsed", "resumed", "signals_or_exits"), 0)
        self.paths = dict.fromkeys(("pinned_binary", "disposable", "system_library", "proc", "device", "system_config", "other_absolute", "unresolved"), 0)
        self.frames = Frames("trace",TRACE_LINE,TRACE_LINES,TRACE_BYTES,self.consume)

    def consume(self, raw):
        row = re.sub(r"^\[pid\s+[0-9]+\]\s+", "", raw.decode("ascii", errors="replace"))
        if row.startswith(("--- ", "+++ ")):
            self.counts["signals_or_exits"] += 1
            return
        if row.startswith("<... "):
            self.counts["resumed"] += 1
            return
        match = re.match(r"([a-z0-9_]+)\(", row)
        if not match:
            self.counts["unparsed"] += 1
            return
        category = CLASSES.get(match[1], "other")
        self.counts[category] += 1
        if category == "file":
            quoted = re.search(r'"([^"\\]*)"(?!\.\.\.)', row)
            self.paths[path_class(quoted[1], self.root, self.binary) if quoted else "unresolved"] += 1

    def result(self):
        return {"call_categories": self.counts, "first_path_classes": self.paths}


def summarize(data, root, binary):
    # Retained test helper; production feeds chunks of at most 8192 bytes.
    trace = Trace(root,binary)
    trace.frames.feed(data)
    trace.frames.finish()
    return trace.result()


class Initialization:
    def __init__(self, ready):
        self.initialized = False
        self.ready = ready
        self.frames = Frames("stdout",STDOUT_LINE,STDOUT_LINES,STDOUT_BYTES,self.consume)

    def consume(self, raw):
        try:
            reply = json.loads(raw)
        except (UnicodeError, ValueError):
            raise StreamHeld("stdout-invalid") from None
        if type(reply) is not dict:
            raise StreamHeld("stdout-invalid")
        if "id" not in reply:
            # Host notifications only. Never respond to a server request.
            if type(reply.get("method")) is not str:
                raise StreamHeld("stdout-invalid")
            return
        result = reply.get("result")
        if (self.initialized or type(reply["id"]) is not int or reply["id"] != 1
                or "method" in reply or "error" in reply or type(result) is not dict):
            raise StreamHeld("initialize-refused")
        version = result.get("userAgent", "")
        if not isinstance(version, str) or not re.search(r"\b0\.172\.0(?:-alpha\.2)?\b",version):
            raise StreamHeld("initialize-refused")
        self.ready()
        self.initialized = True


def terminal_result(trace, initialization, exit_code, drained):
    if not drained:
        return {"state":"stream-timeout"}
    trace.frames.finish()
    initialization.frames.finish()
    if exit_code != 0:
        return {"state":"process-exit-held"}
    if not initialization.initialized or not trace.frames.lines:
        return {"state":"inconclusive"}
    return {"state":"startup-observed", **trace.result()}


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
    trace = Trace(root,binary)
    def ready():
        child.stdin.write(READY)
        child.stdin.flush()
        child.stdin.close()
    initialization = Initialization(ready)
    try:
        child.stdin.write(INIT)
        child.stdin.flush()
        with selectors.DefaultSelector() as sel:
            sel.register(child.stdout, selectors.EVENT_READ, initialization.frames)
            sel.register(child.stderr, selectors.EVENT_READ, trace.frames)
            deadline = time.monotonic() + 15
            while sel.get_map() and time.monotonic() < deadline:
                for key, _ in sel.select(max(0, deadline-time.monotonic())):
                    chunk = os.read(key.fileobj.fileno(), 8192)
                    if not chunk:
                        key.data.finish()
                        sel.unregister(key.fileobj)
                        continue
                    key.data.feed(chunk)
            drained = not sel.get_map()
        if not drained:
            return {"state":"stream-timeout"}
        return terminal_result(trace,initialization,child.wait(timeout=1),drained)
    except StreamHeld as exc:
        return {"state":exc.state}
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


def qualified_binary():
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
    return runner,binary


def main():
    runner,binary=qualified_binary()
    with tempfile.TemporaryDirectory(prefix="pb-startup-", dir=runner) as folder:
        result = probe(binary, Path(folder))
    print(json.dumps({"kind": "codex-startup-characterization", "qualifies_recipient": False,
                      "qualifies_product": False, "confined": False, "complete_trace": False, **result}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit("Optional startup characterization held.") from None
