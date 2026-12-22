"""Separate characterization: private system bus, no forwarding/activation.

Never satisfies the ordinary direct-egress witness. The caller supplies a
fresh, disposable ordinary GUI launch in an isolated network namespace.
Only fixed categories leave this module; profile rows contain metadata, not
bodies, and are discarded immediately; no raw paths or service names emitted.
"""
from contextlib import contextmanager
from pathlib import Path
import os
import queue
import re
import select
import subprocess
import threading
import time
from xml.sax.saxutils import escape

CONTROL = ("org.productbrain.LocalWitness", "/org/productbrain/LocalWitness",
           "org.productbrain.LocalWitness", "Probe")
DBUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
HOUSEKEEPING = {"Hello", "AddMatch", "RemoveMatch", "ListNames", "GetNameOwner",
                "NameHasOwner", "GetConnectionUnixUser", "GetConnectionUnixProcessID",
                "GetConnectionCredentials", "GetId", "ListActivatableNames"}


# Exact static header tuples are diagnostic labels only, never permitted
# traffic. Bodies, dynamic peer identifiers and unrecognized strings never
# leave category(). See GLib 2.80 GNetworkMonitorNM/GDBusProxy and UPower docs.
PROPERTIES = "org.freedesktop.DBus.Properties"
NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
POWER = "org.freedesktop.UPower"
POWER_PATH = "/org/freedesktop/UPower"
STATIC_METHODS = {
    (DBUS, BUS_PATH, DBUS, "StartServiceByName"): "broker_activation",
    (DBUS, BUS_PATH, DBUS, "UpdateActivationEnvironment"): "broker_activation",
    (DBUS, BUS_PATH, DBUS, "RequestName"): "broker_ownership",
    (DBUS, BUS_PATH, DBUS, "ReleaseName"): "broker_ownership",
    (DBUS, BUS_PATH, "org.freedesktop.DBus.Monitoring", "BecomeMonitor"): "broker_monitor",
    (DBUS, BUS_PATH, "org.freedesktop.DBus.Introspectable", "Introspect"): "broker_introspection",
    (DBUS, BUS_PATH, "org.freedesktop.DBus.Peer", "Ping"): "broker_peer",
    (DBUS, BUS_PATH, "org.freedesktop.DBus.Peer", "GetMachineId"): "broker_peer",
}
for method in ("Get", "GetAll"):
    STATIC_METHODS[(DBUS, BUS_PATH, PROPERTIES, method)] = "broker_properties"
    STATIC_METHODS[(NM, NM_PATH, PROPERTIES, method)] = "network_manager_properties"
    STATIC_METHODS[(POWER, POWER_PATH, PROPERTIES, method)] = "upower_properties"
    STATIC_METHODS[(POWER, POWER_PATH + "/devices/DisplayDevice", PROPERTIES, method)] = "upower_properties"
for method in ("EnumerateDevices", "GetDisplayDevice"):
    STATIC_METHODS[(POWER, POWER_PATH, POWER, method)] = "upower_enumeration"
DIAGNOSTIC_CATEGORIES = tuple(sorted(set(STATIC_METHODS.values())))


def configuration(socket):
    """No included system config, service dirs, service helper, or TCP address."""
    return f"""<busconfig>
      <type>system</type>
      <listen>unix:path={escape(str(socket))}</listen>
      <policy context="default">
        <deny own="*"/>
        <allow send_destination="*"/>
        <allow receive_sender="*"/>
        <allow eavesdrop="true"/>
      </policy>
    </busconfig>"""


def category(line):
    if line.startswith("#") or not line.strip():
        return None
    fields = line.rstrip("\n").split("\t")
    if not fields or fields[0] not in {"mc", "mr", "sig", "err"}:
        raise ValueError("unknown profile record")
    if fields[0] != "mc":
        return None
    if len(fields) != 8 or not re.fullmatch(r":[0-9]+\.[0-9]+", fields[3]):
        raise ValueError("unrecognized method-call profile")
    destination, path, interface, member = fields[4:]
    if (destination,path,interface,member) == CONTROL:
        return "control"
    if destination == DBUS and path == BUS_PATH and interface == DBUS and member in HOUSEKEEPING:
        return "bus_housekeeping"
    # Never infer a platform service from a generic Properties/Introspect call.
    return STATIC_METHODS.get((destination,path,interface,member), "other_method")


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


@contextmanager
def bus(scratch):
    """Return (environment, finish) for a caller-controlled isolated app phase.

    Two exact rejected-service probes bound monitor coverage. Only the app and
    its descendants receive the address between probes. Any non-housekeeping
    call, unknown encoding, lost monitor or extra probe remains indeterminate.
    """
    if (not scratch.is_dir() or scratch.is_symlink() or
            scratch.stat().st_uid != os.geteuid() or scratch.stat().st_mode & 0o077):
        raise ValueError("private scratch required")
    # No possible interpretation as a multi-address D-Bus URI.
    socket = scratch / "system.sock"
    if re.fullmatch(r"/[A-Za-z0-9_./ -]+", str(socket)) is None or len(os.fsencode(socket)) >= 100:
        raise ValueError("unsupported disposable socket path")
    config = scratch / "bus.conf"
    config.write_text(configuration(socket), encoding="utf8")
    daemon = subprocess.Popen(["/usr/bin/dbus-daemon", "--nofork", "--config-file="+str(config),
                               "--print-address=1"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, close_fds=True)
    monitor = None
    try:
        if not select.select([daemon.stdout], [], [], 5)[0]:
            raise ValueError("private bus unavailable")
        address = daemon.stdout.readline().strip()
        expected = "unix:path=" + str(socket).replace(" ", "%20")
        if re.fullmatch(re.escape(expected)+r"(?:,guid=[a-f0-9]{32})?", address) is None:
            raise ValueError("unexpected bus address")
        if daemon.poll() is not None:
            raise ValueError("private bus exited")
        monitor = subprocess.Popen(["/usr/bin/dbus-monitor", "--address", address, "--profile",
                                    "type='method_call'"], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, close_fds=True)
        events = queue.Queue(maxsize=4096)
        overflow = threading.Event()
        def reader():
            try:
                for line in monitor.stdout:
                    kind = category(line)
                    if kind is not None:
                        events.put_nowait(kind)
            except (ValueError, queue.Full, UnicodeError):
                overflow.set()
        thread=threading.Thread(target=reader, daemon=True)
        thread.start()

        def probe():
            result=subprocess.run(["/usr/bin/gdbus","call","--address",address,
                                   "--dest",CONTROL[0],"--object-path",CONTROL[1],
                                   "--method",CONTROL[2]+".Probe"], capture_output=True,
                                   timeout=5,text=True)
            if result.returncode == 0 or "org.freedesktop.DBus.Error.ServiceUnknown" not in result.stderr:
                raise ValueError("no-forwarding positive control did not reject")
            # No timing guess: wait for exact probe event.
            counts={"bus_housekeeping":0,"other_method":0, **dict.fromkeys(DIAGNOSTIC_CATEGORIES, 0)}
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                if overflow.is_set() or monitor.poll() is not None:
                    raise ValueError("private monitor unavailable")
                try:
                    kind=events.get(timeout=max(0.01, deadline-time.monotonic()))
                except queue.Empty:
                    break
                if kind == "control":
                    return counts
                counts[kind]+=1
                if kind in DIAGNOSTIC_CATEGORIES:
                    # Preserve the prior total and strict failure condition.
                    counts["other_method"]+=1
            raise ValueError("positive control not observed")

        # Monitor readiness: positive control must be observable. A failed
        # start remains unavailable rather than claiming zero requests.
        time.sleep(.3)
        probe()
        finished=False
        def finish():
            nonlocal finished
            if finished:
                raise ValueError("monitor phase already finished")
            finished=True
            counts=probe()
            if overflow.is_set() or daemon.poll() is not None:
                raise ValueError("private monitor lost")
            return counts
        yield {**os.environ, "DBUS_SYSTEM_BUS_ADDRESS":address},finish
        if not finished:
            raise ValueError("no bounded monitor phase")
    finally:
        if monitor is not None:
            _stop(monitor)
        _stop(daemon)
