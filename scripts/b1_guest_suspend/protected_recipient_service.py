"""Disabled stock guest service contract, for a disposable recipient only.

No systemd service, account, socket, mount, or agent is created by this module.
The existing signed NIC-less guest supervisor must admit and prepare the exact
root and manifest before a later reviewed experiment may use this contract.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess

SERIAL="ProductBrain-B1-Suspend-Guest ds=nocloud"
UID=65533
UNIT="pb-protected-recipient.service"
BASE=Path("/opt/pb-protected-recipient")
ROOT=BASE/"root"
DATA=BASE/"data"
BROKER=Path("/run/pb-protected-recipient/broker.sock")
INNER_BROKER=Path("/run/productbrain-context/broker.sock")
INNER=Path("/opt/productbrain")
BINARY=INNER/"codex"
HELPER=INNER/"mcp_helper.py"
WRAPPER=INNER/"preflight.py"
ADMISSION=INNER/"admission.json"
BINDING=INNER/"product-binding.json"
WIRE=INNER/"protected_mcp_wire.py"
CONFIG=Path("/data/profile/config.toml")
CONFIG_SOURCE=BASE/"config.toml"
# Exact official @openai/codex 0.172.0-linux-x64 ELF member from
# SRI-verified tarball. This is an exact bound, not a generic increased cap.
PINNED_BINARY_SIZE=321244472
PINNED_BINARY_SHA256="ad83b94c093f0cdd8176a6bc8005a461bdf23a759863e157d40f562b8a9d664d"
MAX_BINARY=PINNED_BINARY_SIZE
SHA=re.compile(r"[a-f0-9]{64}")
HEX=re.compile(r"[a-f0-9]{40}")
REVIEWED_HOST_PROOF=None
FIELDS={"candidate","tree","binary_sha256","binary_size","helper_sha256","helper_size",
        "config_sha256","controller_pid","session_id","binding_sha256","wire_sha256","wire_size"}


class Held(ValueError):
    pass


def require(value):
    if not value:raise Held("Protected recipient contract held.")


def unique(pairs):
    value={}
    for key,item in pairs:
        require(key not in value);value[key]=item
    return value


def admission(raw):
    require(type(raw) is bytes and 0<len(raw)<=4096)
    value=json.loads(raw,object_pairs_hook=unique)
    require(type(value) is dict and set(value)==FIELDS)
    for key in ("candidate","tree"):
        require(type(value[key]) is str and HEX.fullmatch(value[key]))
    for key in ("binary_sha256","helper_sha256","config_sha256","binding_sha256","wire_sha256"):
        require(type(value[key]) is str and SHA.fullmatch(value[key]))
    require(type(value["binary_size"]) is int and 0<value["binary_size"]<=MAX_BINARY
            and type(value["helper_size"]) is int and 0<value["helper_size"]<=65536
            and type(value["wire_size"]) is int and 0<value["wire_size"]<=65536
            and type(value["controller_pid"]) is int and value["controller_pid"]>1
            and type(value["session_id"]) is str and re.fullmatch(r"[a-f0-9]{32}",value["session_id"]))
    return value


def config_bytes():
    # Normal stdio MCP, no unrelated inherited FD, token, account or host path.
    return (b'[projects."/data/project"]\ntrust_level = "trusted"\n'
            b'[mcp_servers.productbrain]\ncommand = "/usr/bin/python3"\n'
            b'args = ["-I", "/opt/productbrain/mcp_helper.py"]\n'
            b'cwd = "/data/project"\nstartup_timeout_sec = 8\ntool_timeout_sec = 10\n')


def fixed_launch_argv():
    # Pure description only. A real caller must independently qualify stock
    # systemd and actual resulting namespaces, mount and service identities.
    # Do NOT use a service-manager fallback on a refused host.
    return [
        "/usr/bin/systemd-run","--pipe","--wait","--unit="+UNIT,
        "--property=Type=exec","--property=User=65533","--property=Group=65533",
        "--property=RootDirectory="+str(ROOT),"--property=MountAPIVFS=yes",
        "--property=BindReadOnlyPaths=/usr:/usr "+str(BROKER)+":"+str(INNER_BROKER)+" "+str(CONFIG_SOURCE)+":"+str(CONFIG),
        "--property=BindPaths="+str(DATA)+":/data",
        "--property=ProtectSystem=strict","--property=ReadWritePaths=+/data",
        "--property=ProtectHome=yes","--property=PrivateTmp=yes",
        "--property=PrivateDevices=yes","--property=PrivateNetwork=yes",
        "--property=ProtectProc=invisible","--property=ProcSubset=pid",
        "--property=ProtectKernelTunables=yes","--property=ProtectControlGroups=yes",
        "--property=NoNewPrivileges=yes","--property=CapabilityBoundingSet=",
        "--property=RestrictNamespaces=yes","--property=RestrictSUIDSGID=yes",
        "--property=RestrictAddressFamilies=AF_UNIX","--property=SystemCallFilter=~@mount",
        "--property=KillMode=control-group","--property=TimeoutStopSec=3s",
        "--property=RuntimeMaxSec=60s","--property=WorkingDirectory=/data/project",
        "--setenv=PATH=/usr/bin:/bin","--setenv=HOME=/data/profile",
        "--setenv=CODEX_HOME=/data/profile","--setenv=TMPDIR=/data/tmp",
        "--setenv=XDG_RUNTIME_DIR=/data/run","--setenv=XDG_CONFIG_HOME=/data/profile",
        "--setenv=XDG_DATA_HOME=/data/profile","--setenv=XDG_CACHE_HOME=/data/profile",
        "--setenv=LANG=C","--setenv=LC_ALL=C",
        "--","/usr/bin/python3","-I",str(WRAPPER),
    ]


def stock_guest_guard():
    # Checked only outside service, by dedicated guest root; no testing real
    # machine guards with a service launch.
    require(os.geteuid()==0 and Path("/sys/class/dmi/id/product_serial").read_text().strip()==SERIAL
            and {p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
    check=subprocess.run(["/usr/bin/systemd-detect-virt","--vm"],check=True,capture_output=True,
                         timeout=5,env={"PATH":"/usr/bin:/bin","LANG":"C"})
    require(check.stdout.strip()==b"qemu")


def qualified_launch_argv():
    # Hard disabled. Replacing None alone is not qualification: future caller
    # must implement exact authenticated proof admission and resulting stock
    # namespace/cgroup validation before invoking the returned argv.
    require(REVIEWED_HOST_PROOF is not None)
    raise Held("Reviewed protected service execution is not enabled.")


def exact_file(path,sha,size,max_size,uid=0,mode=None):
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode) and info.st_uid==uid
            and info.st_nlink==1 and not info.st_mode&0o022 and 0<size<=max_size and info.st_size==size
            and (mode is None or stat.S_IMODE(info.st_mode)==mode))
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        before=os.fstat(stream.fileno())
        require((before.st_dev,before.st_ino)==(info.st_dev,info.st_ino))
        require(hashlib.file_digest(stream,"sha256").hexdigest()==sha)
        after=os.fstat(stream.fileno())
    sig=lambda s:(s.st_dev,s.st_ino,s.st_uid,s.st_mode,s.st_size,s.st_ctime_ns,s.st_mtime_ns)
    require(sig(info)==sig(before)==sig(after)==sig(path.lstat()))


def negative_file(path):
    try:fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    except (FileNotFoundError,PermissionError):return
    else:os.close(fd);raise Held("Protected recipient isolation held.")


def negative_ip(family):
    try:client=socket.socket(family,socket.SOCK_STREAM)
    except PermissionError:return
    except OSError as e:
        # RestrictAddressFamilies may report EAFNOSUPPORT or EPERM.
        import errno
        require(e.errno in (errno.EAFNOSUPPORT,errno.EPERM,errno.EACCES))
        return
    client.close();raise Held("Protected recipient network held.")


def negative_unix(path):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(.2)
        try:client.connect(path)
        except (FileNotFoundError,PermissionError):return
        raise Held("Protected recipient IPC held.")


def read_immutable_control(path,maximum):
    """Fixed installed control file; root owned, immutable, exact descriptor."""
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode)
            and info.st_uid==info.st_gid==0 and info.st_nlink==1
            and stat.S_IMODE(info.st_mode)==0o444 and 0<info.st_size<=maximum)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        before=os.fstat(stream.fileno());raw=stream.read(maximum+1);after=os.fstat(stream.fileno())
    sig=lambda s:(s.st_dev,s.st_ino,s.st_uid,s.st_gid,s.st_mode,s.st_nlink,s.st_size,s.st_ctime_ns,s.st_mtime_ns)
    require(sig(info)==sig(before)==sig(after)==sig(path.lstat()) and len(raw)==info.st_size)
    return raw


def read_binding():
    """Internal fixed child only; never accepts a path or product from MCP."""
    require(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    raw=read_immutable_control(ADMISSION,4096)
    record=admission(raw)
    require(json.dumps(record,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")==raw)
    exact_file(WIRE,record["wire_sha256"],record["wire_size"],65536,mode=0o444)
    if __package__:
        from engine.python.protected_mcp_wire import parse_binding
    else:
        from protected_mcp_wire import parse_binding
    return parse_binding(read_immutable_control(BINDING,256),record["binding_sha256"],record["session_id"])


def child_preflight():
    """Internal future wrapper step. No launch, no real data, no model call."""
    require(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<= {UID})
    info=ADMISSION.lstat()
    require(ADMISSION.resolve(strict=True)==ADMISSION and stat.S_ISREG(info.st_mode)
            and info.st_uid==0 and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o444 and 0<info.st_size<=4096)
    record=admission(read_immutable_control(ADMISSION,4096))
    read_binding()
    require(record["binary_size"]==PINNED_BINARY_SIZE and record["binary_sha256"]==PINNED_BINARY_SHA256)
    exact_file(BINARY,record["binary_sha256"],record["binary_size"],MAX_BINARY,mode=0o555)
    exact_file(HELPER,record["helper_sha256"],record["helper_size"],65536,mode=0o444)
    expected=config_bytes()
    require(hashlib.sha256(expected).hexdigest()==record["config_sha256"])
    exact_file(CONFIG,record["config_sha256"],len(expected),4096,uid=0,mode=0o444)
    # Controller must independently verify these synthetic sentinels exist
    # outside the service. No raw file bytes are read or emitted.
    for name in ("selected-db","excluded-db","owner-key"):
        negative_file("/run/pb-protected-recipient/private/"+name)
        negative_file("/proc/"+str(record["controller_pid"])+"/root/run/pb-protected-recipient/private/"+name)
    negative_unix("/run/dbus/system_bus_socket")
    negative_unix("/run/pb-protected-recipient/foreign.sock")
    negative_ip(socket.AF_INET);negative_ip(socket.AF_INET6)
    # stdio relay only: reject inherited unexpected open descriptors.
    for name in os.listdir("/proc/self/fd"):
        require(name.isdigit())
        if int(name)>2:require(not os.path.lexists("/proc/self/fd/"+name))
    require(all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (0,1)))
    return {"state":"synthetic_preflight_observed","qualifies_recipient":False,
            "protected_files_denied":True,"direct_ip_denied":True,"foreign_ipc_denied":True}
