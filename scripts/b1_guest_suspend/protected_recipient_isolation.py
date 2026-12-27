"""Private protected recipient attestation. No service or ordinary grant launch.

A future reviewed disposable guest root supervisor must pin exact filesystem
objects and expected PID from SCM_CREDENTIALS before calling the collector.
No caller-selected endpoint, namespace, process identity or alternate mount.
The collector is hard disabled until stock service behavior is qualified.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import select
import stat

if __package__:
    from .protected_recipient_service import UID, UNIT, Held, require
else:
    from protected_recipient_service import UID, UNIT, Held, require

# Do not confuse validating a projected snapshot with an actual kernel proof.
COLLECTOR_REVIEWED = False
CGROUP = "/system.slice/" + UNIT
BROKER = "/run/productbrain-context/broker.sock"
CONFIG = "/data/profile/config.toml"
REQUIRED = frozenset({"/", "/usr", "/data", BROKER, CONFIG, "/proc", "/dev",
                      "/tmp", "/var/tmp"})
# Stock systemd may add mounts: unknown layout holds, never silently allow a
# broad subtree. Actual qualification must review the exact stock manifest.
OPTIONAL = frozenset({"/sys", "/sys/fs/cgroup", "/dev/pts", "/dev/shm",
                      "/proc/sys", "/proc/sysrq-trigger", "/proc/irq", "/proc/bus",
                      "/proc/kcore", "/proc/keys", "/proc/timer_list",
                      "/proc/sched_debug", "/proc/scsi", "/proc/acpi",
                      "/proc/interrupts", "/proc/kallsyms", "/proc/config.gz",
                      "/proc/latency_stats", "/proc/fs", "/proc/asound",
                      "/proc/pressure", "/proc/sys/kernel/random/boot_id",
                      "/dev/mqueue", "/run", "/run/productbrain-context"})
# Writable scratch devices/paths may exist only within the private mount
# namespace. /dev/pts etc still require exact captured host/guest separation.
WRITABLE = frozenset({"/data", "/tmp", "/var/tmp", "/dev", "/dev/pts",
                       "/dev/shm", "/dev/mqueue"})
MAX_PROC = 65536


@dataclass(frozen=True)
class Mount:
    point: str
    fs: str
    flags: frozenset


@dataclass(frozen=True)
class Pin:
    dev: int
    ino: int
    kind: int


def mountinfo(raw):
    require(type(raw) is str and 0 < len(raw) <= MAX_PROC)
    mounts = {}
    for line in raw.splitlines():
        row = line.split()
        require(row.count("-") == 1)
        sep = row.index("-")
        require(sep >= 6 and len(row) == sep + 4)
        point = row[4]
        # Fixed paths contain no escapes. Never reinterpret escaped paths.
        require(point.startswith("/") and "\\" not in point and point not in mounts
                and point in REQUIRED | OPTIONAL)
        flags = frozenset(row[5].split(","))
        require(("ro" in flags) != ("rw" in flags))
        mounts[point] = Mount(point, row[sep+1], flags)
    require(REQUIRED <= set(mounts))
    return mounts


def status_projection(raw):
    require(type(raw) is str and 0 < len(raw) <= MAX_PROC)
    names = {"Uid", "Gid", "Groups", "CapInh", "CapPrm", "CapEff",
             "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp"}
    items = {}
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        if key in names:
            require(key not in items)
            items[key] = value.split()
    require(set(items) == names)
    require(items["Uid"] == items["Gid"] == [str(UID)] * 4)
    # Stock systemd may include the sole primary group; no extra group.
    require(items["Groups"] in ([], [str(UID)]))
    for key in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
        require(len(items[key]) == 1 and re.fullmatch(r"0{16}", items[key][0]))
    require(items["NoNewPrivs"] == ["1"] and items["Seccomp"] == ["2"])
    return tuple((key, tuple(items[key])) for key in sorted(names))


def cgroup_exact(raw):
    require(type(raw) is str and raw == "0::" + CGROUP + "\n")
    return True


def pin(info):
    return Pin(info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


def validate(*, status, groups, mounts, namespaces, host_namespaces,
             objects, expected_objects, scratch, host_scratch):
    """Strict pure projection; not independent kernel evidence on its own."""
    status_projection(status); cgroup_exact(groups)
    parsed = mountinfo(mounts)
    require(set(namespaces) == set(host_namespaces) == {"mnt", "net"}
            and all(type(namespaces[k]) is int and namespaces[k] > 0
                    and type(host_namespaces[k]) is int and host_namespaces[k] > 0
                    and namespaces[k] != host_namespaces[k] for k in namespaces))
    require(set(objects) == set(expected_objects) == {"/", "/usr", "/data", BROKER, CONFIG})
    for name, value in expected_objects.items():
        require(type(value) is Pin and value.dev >= 0 and value.ino > 0
                and value.kind == (stat.S_IFSOCK if name == BROKER else
                                   stat.S_IFREG if name == CONFIG else stat.S_IFDIR)
                and objects[name] == value)
    for point, observed in parsed.items():
        require(("rw" in observed.flags) == (point in WRITABLE))
        if point in ("/", "/usr", "/data", BROKER, CONFIG):
            # Only local fixed bind backing in signed guest; stock tmpfs or
            # ext4. Other filesystems require their own reviewed admission.
            require(observed.fs in ("ext4", "tmpfs"))
    require(parsed["/proc"].fs == "proc" and parsed["/dev"].fs == "tmpfs")
    require(set(scratch) == set(host_scratch) == {"/tmp", "/var/tmp", "/dev"})
    for name, value in scratch.items():
        require(type(value) is Pin and value.kind == stat.S_IFDIR
                and type(host_scratch[name]) is Pin and value != host_scratch[name])
    return {"state":"synthetic_isolation_projection_validated",
            "qualifies_recipient":False,"qualifies_product":False}


def proc_text(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_PROC+1)
    require(0 < len(raw) <= MAX_PROC)
    return raw.decode("ascii")


def proc_identity(proc):
    row = proc_text(proc/"stat")
    tail = row[row.rfind(")")+2:].split()
    require(len(tail) >= 20 and tail[0] not in ("Z", "X"))
    value = int(tail[19])
    require(value > 0)
    return value, pin((proc/"exe").stat())


def capture(peer_pid, peer_uid, peer_gid, expected_objects):
    """Future stock root-owned disposable guest collector, currently held.

    Caller must have accepted SCM_CREDENTIALS and bind peer's fresh pidfd;
    this never accepts renderer/agent-supplied PIDs or a raw claimed result.
    The repeated read prevents simple change/reuse races, not complete task
    confinement. Exact supported startup/runtime/network/authority proof
    remains required independently before any grant.
    """
    require(COLLECTOR_REVIEWED is True)
    if __package__:
        from .protected_recipient_service import stock_guest_guard
    else:
        from protected_recipient_service import stock_guest_guard
    stock_guest_guard()
    require(type(peer_pid) is int and peer_pid > 1 and
            peer_uid == peer_gid == UID)
    proc = Path("/proc") / str(peer_pid)
    fd = os.pidfd_open(peer_pid)
    try:
        require(not select.select([fd], [], [], 0)[0])
        before = proc_identity(proc)
        def read():
            root = proc/"root"
            ns = {k:(proc/"ns"/k).stat().st_ino for k in ("mnt","net")}
            host_ns = {k:(Path("/proc/self/ns")/k).stat().st_ino for k in ns}
            objects = {k:pin((root/k.lstrip("/")).stat())
                       for k in ("/","/usr","/data",BROKER,CONFIG)}
            scratch = {k:pin((root/k.lstrip("/")).stat()) for k in ("/tmp","/var/tmp","/dev")}
            host_scratch = {k:pin(Path(k).stat()) for k in scratch}
            return dict(status=proc_text(proc/"status"),groups=proc_text(proc/"cgroup"),
                        mounts=proc_text(proc/"mountinfo"),namespaces=ns,
                        host_namespaces=host_ns,objects=objects,
                        expected_objects=expected_objects,scratch=scratch,host_scratch=host_scratch)
        first = read()
        receipt = validate(**first)
        second = read()
        # /proc/status contains changing scheduler counters. Compare only
        # the exact identity/security fields required above, not incidental
        # process telemetry. Other captured kernel metadata must match.
        validate(**second)
        for row in (first, second):
            row["status"] = status_projection(row["status"])
        require(first == second and proc_identity(proc) == before and
                not select.select([fd], [], [], 0)[0])
        return receipt
    except (OSError, ValueError, UnicodeError, IndexError):
        raise Held("Protected recipient isolation held.") from None
    finally:
        os.close(fd)
