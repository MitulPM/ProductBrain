"""Guest-only tracefs calibration: not a stock-agent or FD causality proof.

Never invoke this on a runner. A future reviewed guest payload must authenticate
these source bytes, then call calibrate() inside its designated no-NIC guest.
No mounts, kernel-wide tracing controls, raw trace output, or host fallbacks.
"""
import json
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import time

SERIAL = "ProductBrain-B1-Suspend-Guest ds=nocloud"
ROOT = Path("/sys/kernel/tracing")
EVENTS = (
    ("syscalls", "sys_enter_openat"),
    ("syscalls", "sys_exit_openat"),
    ("syscalls", "sys_enter_read"),
    ("syscalls", "sys_exit_read"),
    ("syscalls", "sys_enter_close"),
    ("syscalls", "sys_exit_close"),
    ("sched", "sched_process_fork"),
    ("sched", "sched_process_exit"),
)
LOSS = ("overrun", "commit overrun", "dropped events")
MAX_TRACE = 8 * 1024 * 1024
MAX_CPUS = 8
RECORD = re.compile(r"^\s*.+?-([0-9]+)\s+\[\d+\]\s+.*?\d+\.\d+:\s+(.*)$")
NAMED_EVENT = re.compile(r"^(\w+):\s")
SYSCALL_EVENT = re.compile(r"^sys_(openat|read|close)(\(|\s+->\s+)")


# Publicly report only these fixed diagnostic stages, never exception text.
# The host may expose stage as a bounded enum, and must retain HELD.
STAGES = (
    "root_guard", "dmi_guard", "nic_guard", "payload_guard", "guest_guard",
    "mount_guard", "instance_create", "instance_setup", "event_inventory",
    "positive_buffer", "positive_loss_before", "positive_filter",
    "positive_execution", "positive_stop", "positive_loss_after",
    "positive_rows", "positive_filter_clear", "positive_loss_gate", "positive_gate",
    "overflow_buffer", "overflow_loss_before", "overflow_filter",
    "overflow_execution", "overflow_stop", "overflow_loss_after",
    "overflow_rows", "overflow_filter_clear", "overflow_gate",
    "cleanup", "timeout", "unknown",
)


class Held(RuntimeError):
    def __init__(self, reason, stage=None):
        super().__init__(reason)
        self.stage = stage


@contextmanager
def at(stage):
    require(stage in STAGES, "invalid_stage")
    try:
        yield
    except Held as error:
        if error.stage is None:
            error.stage = stage
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise Held("stage_unavailable", stage) from error


def require(ok, reason):
    if not ok:
        raise Held(reason)


def bounded(path, limit=65536):
    with path.open("rb") as stream:
        value = stream.read(limit + 1)
    require(len(value) <= limit, "metadata_cap")
    return value.decode("ascii", "strict")


def mount_identity(raw):
    matches = []
    for row in raw.splitlines():
        fields = row.split()
        if len(fields) >= 10 and fields[4] == str(ROOT):
            sep = fields.index("-")
            if fields[3] == "/" and fields[sep+1] == "tracefs":
                matches.append(fields[0])
            else:
                return False
    return len(matches) == 1


def guest_guard():
    with at("root_guard"):
        require(os.geteuid() == 0, "not_root")
    with at("dmi_guard"):
        require(bounded(Path("/sys/class/dmi/id/product_serial")).strip() == SERIAL, "wrong_dmi")
    with at("nic_guard"):
        require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"}, "nic_present")
    with at("payload_guard"):
        require(Path(__file__).resolve() == Path("/run/pb-suspend-preview/tracefs_calibration.py"),
                "wrong_payload")
    with at("guest_guard"):
        result = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True,
                                timeout=5, check=False)
        require(result.returncode == 0 and result.stdout.strip() == b"qemu", "wrong_guest")
    with at("mount_guard"):
        require(ROOT.resolve(strict=True) == ROOT and mount_identity(
            bounded(Path("/proc/self/mountinfo"), 1024 * 1024)), "tracefs_unavailable")


def write(instance, name, value):
    # Callers supply only fixed instance-relative paths; never global controls.
    require(not name.startswith("/") and ".." not in name.split("/"), "invalid_control")
    (instance / name).write_text(value + "\n", encoding="ascii")


def parse_stats(raw):
    rows = {}
    for line in raw.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() in LOSS:
            key = key.strip()
            require(key not in rows and re.fullmatch(r"\d+", value.strip()) is not None,
                    "invalid_loss_counter")
            rows[key] = int(value.strip())
    require(set(rows) == set(LOSS), "missing_loss_counter")
    return rows


def stats(instance):
    cpus = sorted(p for p in (instance / "per_cpu").iterdir()
                  if re.fullmatch(r"cpu[0-9]+", p.name))
    require(0 < len(cpus) <= MAX_CPUS, "cpu_inventory_unavailable")
    return {p.name: parse_stats(bounded(p / "stats")) for p in cpus}


def delta(before, after):
    require(before.keys() == after.keys(), "cpu_inventory_changed")
    require(all(after[c][k] >= before[c][k] for c in before for k in LOSS),
            "loss_counter_reset")
    return {k: sum(after[c][k] - before[c][k] for c in before) for k in LOSS}


def event_counts(raw, pid):
    result = {event: 0 for _, event in EVENTS}
    for line in raw.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = RECORD.match(line)
        require(match is not None, "unrecognized_trace_row")
        who, payload = match.groups()
        named = NAMED_EVENT.match(payload)
        syscall = SYSCALL_EVENT.match(payload)
        if named:
            event = named.group(1)
        elif syscall:
            name, suffix = syscall.groups()
            event = "sys_" + ("enter_" if suffix == "(" else "exit_") + name
        else:
            raise Held("unrecognized_trace_event")
        require(int(who) == pid and event in result, "unexpected_trace_row")
        result[event] += 1
    return result


def wait_child(pid):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            return status
        time.sleep(.01)
    raise Held("control_timeout", "timeout")


def control(pipe, repetitions):
    try:
        if os.read(pipe, 1) != b"Y":
            os._exit(2)
        os.close(pipe)
        for _ in range(repetitions):
            fd = os.open("/dev/null", os.O_RDONLY | os.O_CLOEXEC)
            if os.read(fd, 1) != b"":
                os._exit(2)
            os.close(fd)
        child = os.fork()
        if child == 0:
            os._exit(0)
        _, status = os.waitpid(child, 0)
        os._exit(0 if status == 0 else 2)
    except BaseException:
        os._exit(2)


def buffer_readback(requested_kb, raw):
    # Stock x86 Linux reports the allocated ring size, rounded by the usable
    # bytes per page (4096 minus the ring header). A 256 KiB request can read
    # back as 259 KiB. Allow only this bounded page rounding, not arbitrary
    # expansion. The tiny overflow buffer still requires actual known loss.
    value = raw.strip()
    require(re.fullmatch(r"[0-9]{1,4}", value) is not None,
            "unexpected_buffer_size")
    size = int(value)
    require((requested_kb == 256 and 256 <= size <= 260)
            or (requested_kb == 1 and 1 <= size <= 16),
            "unexpected_buffer_size")
    return size


def run_phase(instance, repetitions, buffer_kb, phase):
    require(phase in ("positive", "overflow"), "invalid_phase")
    with at(phase+"_buffer"):
        write(instance, "tracing_on", "0")
        write(instance, "buffer_size_kb", str(buffer_kb))
        buffer_readback(buffer_kb, bounded(instance / "buffer_size_kb"))
        write(instance, "trace", "")
    with at(phase+"_loss_before"):
        before = stats(instance)
    with at(phase+"_execution"):
        read_fd, write_fd = os.pipe()
        try:
            pid = os.fork()
        except BaseException:
            os.close(read_fd);os.close(write_fd)
            raise
        if pid == 0:
            os.close(write_fd)
            control(read_fd, repetitions)
        os.close(read_fd)
    reaped = False
    try:
        # Exact PID filtering; descendant tracing deliberately disabled.
        with at(phase+"_filter"):
            write(instance, "set_event_pid", str(pid))
            require(bounded(instance / "set_event_pid").split() == [str(pid)], "pid_filter_unavailable")
            write(instance, "tracing_on", "1")
            require(bounded(instance / "tracing_on").strip() == "1", "tracing_unavailable")
        with at(phase+"_execution"):
            require(os.write(write_fd, b"Y") == 1, "control_release_failed")
            status = wait_child(pid)
            reaped = True
            require(status == 0, "control_failed")
    finally:
        with at(phase+"_stop"):
            try:
                os.close(write_fd)
                write(instance, "tracing_on", "0")
            finally:
                if not reaped:
                    # Unreaped direct child, not an externally selected PID.
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    os.waitpid(pid, 0)
    with at(phase+"_stop"):
        require(bounded(instance / "tracing_on").strip() == "0", "trace_not_stopped")
    with at(phase+"_loss_after"):
        losses = delta(before, stats(instance))
    with at(phase+"_rows"):
        counts = event_counts(bounded(instance / "trace", MAX_TRACE), pid)
    with at(phase+"_filter_clear"):
        write(instance, "set_event_pid", "")
    return counts, losses


def calibrate():
    guest_guard()
    with at("instance_create"):
        instance = ROOT / "instances" / ("pb-b1-calibration-" + secrets.token_hex(8))
        instance.mkdir(mode=0o700)
    try:
        with at("instance_setup"):
            write(instance, "tracing_on", "0")
            write(instance, "current_tracer", "nop")
            require(bounded(instance / "current_tracer").strip() == "nop", "unexpected_tracer")
            write(instance, "options/event-fork", "0")
            require(bounded(instance / "options/event-fork").strip() == "0", "descendant_filter_unavailable")
            write(instance, "options/overwrite", "1")
            require(bounded(instance / "options/overwrite").strip() == "1", "overwrite_unavailable")
            write(instance, "events/enable", "0")
        with at("event_inventory"):
            ids = {}
            for group, event in EVENTS:
                path = "events/" + group + "/" + event
                ids[event] = int(bounded(instance / path / "id").strip())
                require(ids[event] > 0 and len(set(ids.values())) == len(ids), "event_id_unavailable")
                write(instance, path + "/enable", "1")
                require(bounded(instance / path / "enable").strip() == "1", "event_unavailable")
        positive, no_loss = run_phase(instance, 4, 256, "positive")
        with at("positive_loss_gate"):
            require(not any(no_loss.values()), "positive_loss_held")
        with at("positive_gate"):
            require(all(positive[event] > 0 for _, event in EVENTS), "positive_control_held")
            require(all(positive[name] >= 4 for _, name in EVENTS if name.startswith("sys_")),
                    "positive_count_held")
        flood, lost = run_phase(instance, 8192, 1, "overflow")
        with at("overflow_gate"):
            require(lost["overrun"] > 0 and flood["sys_enter_openat"] < 8192,
                    "forced_overrun_not_observed")
        return {"state":"observed_calibration", "event_ids":ids,
                "positive_counts":positive, "positive_loss":no_loss,
                "overflow_counts":flood, "overflow_loss":lost,
                "overflow_observation":"held_due_to_loss",
                "fd_object_causality_qualified":False,"stock_broker_causality_qualified":False}
    finally:
        with at("cleanup"):
            try:
                write(instance, "tracing_on", "0")
                write(instance, "events/enable", "0")
            finally:
                instance.rmdir()


def report():
    try:
        result = calibrate()
    except (Held, OSError, ValueError, subprocess.SubprocessError) as error:
        # Do not leak trace rows, paths, exception strings, PIDs or host state.
        stage=error.stage if isinstance(error,Held) and error.stage in STAGES else "unknown"
        result = {"state":"held", "stage":stage, "fd_object_causality_qualified":False,
                  "stock_broker_causality_qualified":False}
    return result


if __name__ == "__main__":
    def interrupted(_signum, _frame):
        raise Held("control_interrupted", "timeout")
    signal.signal(signal.SIGTERM, interrupted)
    print(json.dumps(report(),sort_keys=True,separators=(",",":")))
