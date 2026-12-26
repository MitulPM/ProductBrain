"""Hosted native qualification diagnostics. All measurements are non-gating."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import signal
import stat
import time

LANES = ("ordinary", "legacy", "discovery")
MARKER = re.compile(rb"PRODUCTBRAIN_[A-Z0-9_]+_PASS\n")
MAX_LOG_BYTES = 8 * 1024 * 1024


def terminal_count(path):
    """Count only unique, complete marker lines, never return their contents."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_size > MAX_LOG_BYTES):
                return None
            raw = stream.read(min(info.st_size, MAX_LOG_BYTES))
            return len({line for line in raw.splitlines(keepends=True)
                        if len(line) <= 256 and MARKER.fullmatch(line)})
    except FileNotFoundError:
        return 0
    except OSError:
        return None


def runner_sample(proc=Path("/proc")):
    """Bounded aggregate CPU counters and available memory, no process data."""
    cpu = available = None
    try:
        with (proc / "stat").open("r", encoding="ascii") as stream:
            fields = stream.readline(512).split()
        # Linux guest/guest_nice are already included in user/nice.
        if fields[0] == "cpu" and len(fields) >= 9:
            ticks = [int(value) for value in fields[1:9]]
            if all(value >= 0 for value in ticks):
                total = sum(ticks)
                cpu = (total, total - ticks[3] - ticks[4])
    except (OSError, ValueError, IndexError, UnicodeError):
        pass
    try:
        with (proc / "meminfo").open("r", encoding="ascii") as stream:
            for line in stream.read(4096).splitlines():
                match = re.fullmatch(r"MemAvailable:\s+(\d+) kB", line)
                if match:
                    available = int(match.group(1)) // 1024
                    break
    except (OSError, ValueError, UnicodeError):
        pass
    return cpu, available


def busy_percent(previous, current):
    if previous is None or current is None:
        return None
    total, busy = (current[i] - previous[i] for i in (0, 1))
    return round(100 * busy / total, 1) if 0 <= busy <= total and total > 0 else None


def progress_line(root, elapsed_ms, previous, sample):
    cpu, available = sample
    return "Native CI progress: " + json.dumps({
        "elapsed_ms": elapsed_ms,
        "terminal_counts": {lane: terminal_count(root / ("gui-" + lane + ".log")) for lane in LANES},
        "runner_cpu_busy_pct": busy_percent(previous, cpu),
        "runner_mem_available_mib": available,
    }, sort_keys=True, separators=(",", ":"))


def arm_parent_death(expected_parent):
    """No orphan diagnostic if the owning shell dies, including the setup race."""
    if expected_parent <= 1 or os.getppid() != expected_parent:
        return False
    try:
        # Linux PR_SET_PDEATHSIG; no privileges or subprocess needed.
        libc = ctypes.CDLL(None, use_errno=True)
        prctl = libc.prctl
        prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        prctl.restype = ctypes.c_int
        return (prctl(1, signal.SIGTERM, 0, 0, 0) == 0
                and os.getppid() == expected_parent)
    except (OSError, AttributeError):
        return False


def monitor(root, interval=60):
    start = time.monotonic()
    previous = None
    while True:
        sample = runner_sample()
        print(progress_line(root, int((time.monotonic() - start) * 1000), previous, sample), flush=True)
        previous = sample[0]
        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("parent", type=int)
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true" or not arm_parent_death(args.parent):
        return 0  # diagnostics unavailable, never qualify/fail a native gate
    monitor(args.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
