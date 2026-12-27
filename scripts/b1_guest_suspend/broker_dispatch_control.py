"""Optional dedicated guest-only private stock D-Bus dispatch/FD calibration.

No product, existing bus, actual provider, or host policy. Synthetic controls
only; exact control reconciliation does NOT prove complete broker/kernel loss
accounting. Never launched by import or the existing guest workflow.
"""
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

BUS = "org.productbrain.SyntheticControl"
OBJ = "/org/productbrain/SyntheticControl"
IFACE = BUS
SERIAL = "ProductBrain-B1-Suspend-Guest ds=nocloud"
UNIQUE = re.compile(r":[0-9]+\.[0-9]+\Z")
TEXT = b"synthetic-fd-control"
MAX = 128


class Held(ValueError):
    pass


def require(ok):
    if not ok:
        raise Held()


def guest_only():
    require(Path("/sys/class/dmi/id/product_serial").read_text().strip() == SERIAL)
    require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"})
    require(Path("/run/pb-suspend-preview/broker_dispatch_control.py").resolve() == Path(__file__).resolve())


def trusted(path):
    path = Path(path).resolve(strict=True)
    info = path.stat()
    require(path.is_relative_to("/usr") and stat.S_ISREG(info.st_mode)
            and info.st_uid == 0 and not info.st_mode & 0o022)
    return path


def reconcile(rows, expected):
    """Exact finite control sequence, no inferred delivery from requested name."""
    if len(expected) != 2 or len(rows) != 4 or len(set(rows)) != 4:
        return False
    for client, serial, destination, receiver in expected:
        if (not UNIQUE.fullmatch(client) or not UNIQUE.fullmatch(receiver)
                or type(serial) is not int or serial <= 0
                or destination not in (BUS, receiver)):
            return False
        if rows.count(("call", client, destination, serial)) != 1:
            return False
        if rows.count(("reply", receiver, client, serial)) != 1:
            return False
    return (expected[0][0] == expected[1][0] and expected[0][3] == expected[1][3]
            and expected[0][1] != expected[1][1] and expected[0][2] == BUS
            and expected[1][2] == expected[1][3])


def connect(address, loop=None):
    import dbus
    # Only caller-constructed synthetic address under the dedicated guest tmp
    # directory. Never connect to system/session default or any abstract bus.
    require(re.fullmatch(r"unix:path=/tmp/pb-dispatch-[A-Za-z0-9_]+/bus(?:,guid=[a-f0-9]+)?", address))
    return dbus.bus.BusConnection(address, mainloop=loop)


def service():
    guest_only()
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    bus = connect(os.environ.get("DBUS_STARTER_ADDRESS", ""), DBusGMainLoop())
    name = dbus.service.BusName(BUS, bus=bus, do_not_queue=True)
    loop = GLib.MainLoop()
    class Control(dbus.service.Object):
        count = 0
        @dbus.service.method(IFACE, in_signature="h", out_signature="tt")
        def Transfer(self, descriptor):
            fd = descriptor.take()
            try:
                info = os.fstat(fd)
                require(stat.S_ISSOCK(info.st_mode))
                require(os.write(fd, TEXT) == len(TEXT))
                self.count += 1
                require(self.count <= 2)
                if self.count == 2:
                    GLib.idle_add(lambda: (loop.quit(), False)[1])
                return dbus.UInt64(info.st_dev), dbus.UInt64(info.st_ino)
            finally:
                os.close(fd)
    obj = Control(name, OBJ)
    GLib.timeout_add_seconds(6, lambda: (loop.quit(), False)[1])
    loop.run()
    require(obj.count == 2)
    bus.flush()
    bus.close()


def client():
    guest_only()
    import dbus
    bus = connect(os.environ.get("PB_SYNTHETIC_BUS", ""))
    require(not bus.name_has_owner(BUS))
    records = []
    pidfd = None
    try:
        for index in range(2):
            destination = BUS if not index else records[0][3]
            if index:
                require(not select.select([pidfd], [], [], 0)[0])
                require(str(bus.get_name_owner(BUS)) == destination)
            adopted, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with adopted, receiver:
                receiver.settimeout(2)
                identity = os.fstat(adopted.fileno())
                call = dbus.lowlevel.MethodCallMessage(destination, OBJ, IFACE, "Transfer")
                call.append(dbus.types.UnixFd(adopted.fileno()), signature="h")
                reply = bus.send_message_with_reply_and_block(call, timeout=3)
                require(reply.get_reply_serial() == call.get_serial())
                peer = str(reply.get_sender())
                require(UNIQUE.fullmatch(peer) and (not index or peer == destination))
                require(tuple(int(v) for v in reply.get_args_list()) == (identity.st_dev, identity.st_ino))
                adopted.close()
                require(receiver.recv(64) == TEXT)
                records.append((bus.get_unique_name(), call.get_serial(), destination, peer))
                if not index:
                    pid = int(bus.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (peer,), timeout=2))
                    pidfd = os.pidfd_open(pid)
                    require(not select.select([pidfd], [], [], 0)[0])
                    require(str(bus.get_name_owner(BUS)) == peer)
                    require(int(bus.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus",
                             "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (peer,), timeout=2)) == pid)
        require(select.select([pidfd], [], [], 2)[0])
        require(not bus.name_has_owner(BUS))
    finally:
        if pidfd is not None:
            os.close(pidfd)
        bus.close()
    # Private pipe to the synthetic controller only; never public diagnostics.
    print(json.dumps(records), flush=True)


def terminate(process):
    if process is None:
        return
    # Dedicated process group contains stock daemon and its synthetic service.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=2)


def run():
    guest_only()
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    daemon = trusted("/usr/bin/dbus-daemon")
    python = trusted("/usr/bin/python3")
    script = Path(__file__).resolve(strict=True)
    require(not any(c.isspace() for c in str(script)))
    with tempfile.TemporaryDirectory(prefix="pb-dispatch-", dir="/tmp") as folder:
        root = Path(folder)
        service_dir = root / "services"
        service_dir.mkdir(mode=0o700)
        (service_dir / (BUS + ".service")).write_text(
            "[D-BUS Service]\nName=" + BUS + "\nExec=" + str(python) + " " + str(script) + " --service\n")
        address = "unix:path=" + str(root / "bus")
        config = root / "bus.conf"
        config.write_text('<busconfig><type>session</type><listen>' + address +
            '</listen><auth>EXTERNAL</auth><servicedir>' + str(service_dir) +
            '</servicedir><policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>')
        env = {"PATH": "/usr/bin:/bin", "HOME": folder, "TMPDIR": folder, "LANG": "C"}
        broker = child = monitor = None
        try:
            broker = subprocess.Popen([str(daemon), "--nofork", "--config-file=" + str(config)],
                                      cwd=root, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            limit = time.monotonic() + 3
            while not (root / "bus").exists():
                require(broker.poll() is None and time.monotonic() < limit)
                time.sleep(.01)
            monitor = connect(address, DBusGMainLoop())
            rows = []
            overflow = []
            def capture(_, message):
                # No body inspection. All messages are from synthetic private
                # bus. Record only fixed control header correspondence.
                if message.get_type() == dbus.lowlevel.MESSAGE_TYPE_METHOD_CALL and (
                    message.get_interface(), message.get_member(), message.get_path()) == (IFACE, "Transfer", OBJ):
                    row = ("call", str(message.get_sender()), str(message.get_destination()), message.get_serial())
                elif message.get_type() == dbus.lowlevel.MESSAGE_TYPE_METHOD_RETURN:
                    row = ("reply", str(message.get_sender()), str(message.get_destination()), message.get_reply_serial())
                else:
                    return
                if len(rows) < MAX:
                    rows.append(row)
                else:
                    overflow.append(True)
            monitor.add_message_filter(capture)
            monitor.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring",
                                  "BecomeMonitor", "asu", ([], 0), timeout=2)
            child = subprocess.Popen([str(python), str(script), "--client"], env={**env, "PB_SYNTHETIC_BUS": address},
                                     cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
            context = GLib.MainContext.default()
            deadline = time.monotonic() + 9
            while child.poll() is None or context.pending():
                require(time.monotonic() < deadline and not overflow)
                if context.pending():
                    context.iteration(False)
                else:
                    time.sleep(.01)
            require(child.returncode == 0)
            raw = child.stdout.read(2049)
            require(len(raw) <= 2048)
            expected = json.loads(raw)
            require(len(expected) == 2)
            # Filter replies only by actual expected service unique sender and
            # client recipient. Missing/duplicate/unexpected control call fails.
            peers = {(e[3], e[0]) for e in expected}
            relevant = [row for row in rows if row[0] == "call" or (row[1], row[2]) in peers]
            require(reconcile(relevant, expected))
            require(not reconcile(relevant[:-1], expected))  # deterministic omission control
            altered = [list(e) for e in expected]
            altered[1][3] = ":999.999"
            require(not reconcile(relevant, altered))
            # No claim of kernel/global observation: only explicit synthetic
            # control counts and the deliberate omission/mismatch checks.
            return {"state": "synthetic_dispatch_controls_observed", "control_calls": 2,
                    "control_replies": 2, "fd_adoptions": 2, "service_pidfd_terminal": True, "omission_refused": True,
                    "incarnation_mismatch_refused": True, "whole_broker_loss_accounted": False,
                    "delegated_kernel_observed": False, "qualifies_product": False}
        finally:
            if monitor is not None:
                monitor.close()
            terminate(child)
            terminate(broker)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--service"]:
            service()
        elif sys.argv[1:] == ["--client"]:
            client()
        elif not sys.argv[1:]:
            print(json.dumps(run(), sort_keys=True))
        else:
            raise Held()
    except Exception:
        raise SystemExit("Synthetic dispatch calibration held.") from None
