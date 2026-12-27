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
import struct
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
STAGES = frozenset(("guest_guard","dependencies","daemon_start","monitor_connect","monitor_permission",
                    "client_start","client_wait","client_timeout","client_result",
                    "client_connect","activation_precondition","first_activation_request",
                    "first_fd_transfer","service_identity","second_recipient",
                    "second_request","second_fd_transfer","terminal_pidfd","terminal_name",
                    "reconciliation","cleanup","unknown"))
SERVICE_STAGES = frozenset(("none","service_connect","service_name","service_ready",
                            "service_first_fd","service_second_fd","service_terminal","invalid"))



class Held(ValueError):
    pass


class Stage:
    def __init__(self, name="unknown"):
        self.set(name)

    def set(self,name):
        if name not in STAGES:
            raise Held()
        self.name=name

    def result(self, service="none"):
        return {"state":"held","stage":self.name,
                "service_stage":service if service in SERVICE_STAGES else "invalid"}


def _record_service_stage(name):
    # Fixed private diagnostic in the already-created synthetic directory.
    # Never write arbitrary path/content or use public service diagnostics.
    require(name in SERVICE_STAGES-{"none","invalid"})
    root=Path(os.environ.get("HOME",""))
    require(re.fullmatch(r"/tmp/pb-dispatch-[A-Za-z0-9_]+",str(root)))
    info=root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and info.st_mode&0o777==0o700)
    fd=os.open(root/"service-stage",os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd);raw=(name+"\n").encode("ascii")
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                and info.st_mode&0o777==0o600 and info.st_size+len(raw)<=512)
        require(os.write(fd,raw)==len(raw))
    finally:
        os.close(fd)


def service_stage(name):
    # Diagnostic absence is not an added prerequisite for control success.
    # Daemon activation may sanitize HOME; do not broaden or alter its policy.
    try:
        _record_service_stage(name)
    except Exception:
        pass


def last_service_stage(root):
    try:
        fd=os.open(root/"service-stage",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        try:
            info=os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1
                    or info.st_mode&0o777!=0o600 or not 0<info.st_size<=512):
                return "invalid"
            raw=os.read(fd,513)
            rows=raw.decode("ascii").splitlines()
            if len(raw)!=info.st_size or not raw.endswith(b"\n") or not rows or any(row not in SERVICE_STAGES-{"none","invalid"} for row in rows):
                return "invalid"
            return rows[-1]
        finally:
            os.close(fd)
    except FileNotFoundError:
        return "none"
    except (OSError,UnicodeError):
        return "invalid"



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
    service_stage("service_connect")
    bus = connect(os.environ.get("DBUS_STARTER_ADDRESS", ""), DBusGMainLoop())
    service_stage("service_name")
    name = dbus.service.BusName(BUS, bus=bus, do_not_queue=True)
    loop = GLib.MainLoop()
    class Control(dbus.service.Object):
        count = 0
        @dbus.service.method(IFACE, in_signature="h", out_signature="tt")
        def Transfer(self, descriptor):
            service_stage("service_first_fd" if self.count==0 else "service_second_fd")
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
    service_stage("service_ready")
    GLib.timeout_add_seconds(6, lambda: (loop.quit(), False)[1])
    loop.run()
    require(obj.count == 2)
    service_stage("service_terminal")
    bus.flush()
    bus.close()


def client(stage, traced=False):
    stage.set("guest_guard")
    guest_only()
    import dbus
    stage.set("client_connect")
    bus = connect(os.environ.get("PB_SYNTHETIC_BUS", ""))
    stage.set("activation_precondition")
    require(not bus.name_has_owner(BUS))
    records = [];objects=[];service_pid=None
    pidfd = None
    try:
        for index in range(2):
            destination = BUS if not index else records[0][3]
            if index:
                stage.set("second_recipient")
                require(not select.select([pidfd], [], [], 0)[0])
                require(str(bus.get_name_owner(BUS)) == destination)
            stage.set("first_activation_request" if not index else "second_request")
            adopted, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with adopted, receiver:
                receiver.settimeout(2)
                identity = os.fstat(adopted.fileno())
                receiver_identity=os.fstat(receiver.fileno())
                if traced:
                    require(identity.st_ino>0 and receiver_identity.st_ino>0 and identity.st_ino!=receiver_identity.st_ino)
                    objects.append([identity.st_ino,receiver_identity.st_ino])
                call = dbus.lowlevel.MethodCallMessage(destination, OBJ, IFACE, "Transfer")
                call.append(dbus.types.UnixFd(adopted.fileno()), signature="h")
                # dbus-python lowlevel Connection takes timeout_s, unlike
                # the high-level call_blocking timeout keyword. Positional
                # timeout works with the stock C binding and remains 3s.
                reply = bus.send_message_with_reply_and_block(call, 3)
                stage.set("first_fd_transfer" if not index else "second_fd_transfer")
                require(reply.get_reply_serial() == call.get_serial())
                peer = str(reply.get_sender())
                require(UNIQUE.fullmatch(peer) and (not index or peer == destination))
                require(tuple(int(v) for v in reply.get_args_list()) == (identity.st_dev, identity.st_ino))
                adopted.close()
                require(receiver.recv(64) == TEXT)
                records.append((bus.get_unique_name(), call.get_serial(), destination, peer))
                if not index:
                    stage.set("service_identity")
                    pid = int(bus.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (peer,), timeout=2))
                    pidfd = os.pidfd_open(pid)
                    service_pid=pid
                    require(not select.select([pidfd], [], [], 0)[0])
                    require(str(bus.get_name_owner(BUS)) == peer)
                    require(int(bus.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus",
                             "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (peer,), timeout=2)) == pid)
        stage.set("terminal_pidfd")
        require(select.select([pidfd], [], [], 2)[0])
        stage.set("terminal_name")
        require(not bus.name_has_owner(BUS))
    finally:
        if pidfd is not None:
            os.close(pidfd)
        bus.close()
    # Private pipe to the synthetic controller only; never public diagnostics.
    if traced:
        require(type(service_pid) is int and service_pid>1 and len(objects)==2 and len({x for pair in objects for x in pair})==4)
        print(json.dumps({"records":records,"objects":objects,"client_pid":os.getpid(),"service_pid":service_pid}),flush=True)
    else:print(json.dumps(records), flush=True)


def terminate(process, *, graceful=False):
    if process is None:
        return
    # Dedicated process group contains stock daemon and its synthetic service.
    try:
        os.killpg(process.pid, signal.SIGTERM if graceful else signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if graceful:
            os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=2)
        raise


def monitor_identity(monitor,daemon_pid):
    # Official dbus-python Connection.get_unix_fd is metadata-only; do not
    # read, write, select, transfer or take ownership of this borrowed fd.
    fd=monitor.get_unix_fd()
    require(type(fd) is int and fd>=0)
    info=os.fstat(fd)
    # Metadata-only duplicate of the connection socket; ownership remains
    # with libdbus. No body IO, selector, inheritance or transport override.
    with socket.fromfd(fd,socket.AF_UNIX,socket.SOCK_STREAM) as metadata:
        creds=struct.Struct("3i")
        require(metadata.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM and
                creds.unpack(metadata.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,creds.size))
                ==(daemon_pid,os.geteuid(),os.getegid()) and
                os.fstat(metadata.fileno()).st_ino==info.st_ino)
    require(stat.S_ISSOCK(info.st_mode) and info.st_ino>0 and
            os.readlink(f"/proc/self/fd/{fd}")==f"socket:[{info.st_ino}]")
    return fd,info.st_dev,info.st_ino


def run(stage,traced=False):
    stage.set("guest_guard")
    guest_only()
    stage.set("dependencies")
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
            stage.set("daemon_start")
            broker = subprocess.Popen([str(daemon), "--nofork", "--config-file=" + str(config)],
                                      cwd=root, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            limit = time.monotonic() + 3
            while not (root / "bus").exists():
                require(broker.poll() is None and time.monotonic() < limit)
                time.sleep(.01)
            stage.set("monitor_connect")
            monitor = connect(address, DBusGMainLoop())
            monitor_pin=monitor_identity(monitor,broker.pid) if traced else None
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
            stage.set("monitor_permission")
            monitor.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring",
                                  "BecomeMonitor", "asu", ([], 0), timeout=2)
            stage.set("client_start")
            child = subprocess.Popen([str(python),str(script),"--traced-client" if traced else "--client"], env={**env, "PB_SYNTHETIC_BUS": address},
                                     cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
            stage.set("client_wait")
            context = GLib.MainContext.default()
            deadline = time.monotonic() + 9
            while child.poll() is None or context.pending():
                if time.monotonic() >= deadline:
                    stage.set("client_timeout")
                    raise Held()
                require(not overflow)
                if context.pending():
                    context.iteration(False)
                else:
                    time.sleep(.01)
            stage.set("client_result")
            raw = child.stdout.read(2049)
            require(len(raw) <= 2048)
            expected = json.loads(raw)
            if child.returncode != 0:
                if (type(expected) is dict and set(expected)=={"state","stage","service_stage"}
                        and expected["state"]=="held" and type(expected["stage"]) is str
                        and expected["stage"] in STAGES and expected["service_stage"]=="none"):
                    stage.set(expected["stage"])
                raise Held()
            stage.set("reconciliation")
            private=None
            if traced:
                require(type(expected) is dict and set(expected)=={"records","objects","client_pid","service_pid"})
                require(expected["client_pid"]==child.pid and type(expected["service_pid"]) is int
                        and expected["service_pid"]>1 and expected["service_pid"] not in (child.pid,broker.pid,os.getpid()))
                objects=expected["objects"]
                require(type(objects) is list and len(objects)==2 and all(type(pair) is list and len(pair)==2 and
                        all(type(inode) is int and inode>0 for inode in pair) for pair in objects)
                        and len({inode for pair in objects for inode in pair})==4)
                require(monitor_identity(monitor,broker.pid)==monitor_pin and
                        monitor_pin[2] not in {inode for pair in objects for inode in pair})
                private={"controller_pid":os.getpid(),"daemon_pid":broker.pid,
                         "client_pid":child.pid,"service_pid":expected["service_pid"],"objects":objects,
                         "monitor_inode":monitor_pin[2]}
                expected=expected["records"]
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
            result={"state": "synthetic_dispatch_controls_observed", "control_calls": 2,
                    "control_replies": 2, "fd_adoptions": 2, "service_pidfd_terminal": True, "omission_refused": True,
                    "incarnation_mismatch_refused": True, "whole_broker_loss_accounted": False,
                    "delegated_kernel_observed": False, "qualifies_product": False}
            if traced:result["private_trace_receipt"]=private
            return result
        except Exception:
            return stage.result(last_service_stage(root))
        finally:
            try:
                try:
                    if monitor is not None:
                        monitor.close()
                finally:
                    try:
                        terminate(child)
                    finally:
                        terminate(broker,graceful=traced)
            except Exception:
                stage.set("cleanup")
                raise


if __name__ == "__main__":
    stage=Stage()
    try:
        if sys.argv[1:] == ["--service"]:
            service()
        elif sys.argv[1:] == ["--client"]:
            client(stage)
        elif sys.argv[1:] == ["--traced-client"]:
            client(stage,traced=True)
        elif sys.argv[1:] == ["--traced-control"]:
            print(json.dumps(run(stage,traced=True),sort_keys=True))
        elif not sys.argv[1:]:
            print(json.dumps(run(stage), sort_keys=True))
        else:
            raise Held()
    except Exception:
        if sys.argv[1:] != ["--service"]:
            print(json.dumps(stage.result(),sort_keys=True),flush=True)
        raise SystemExit(1) from None
