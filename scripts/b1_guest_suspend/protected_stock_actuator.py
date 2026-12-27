"""Stock-only signed guest diagnostic, independent of Codex startup.

No Codex, MCP, real account, grant, or recipient proof. The source controller must
have already verified the signed NIC-less guest payload. Failure is held and
the outer disposable guest is disposed; never fall back to host services.
"""
import json
import hashlib
import re
import os
from pathlib import Path
import select
import socket
import stat
import subprocess
import sys
import time

SOURCE=Path('/run/pb-suspend-preview')
CHILD=Path('/opt/productbrain/stock_actuator.py')

if not __package__ and Path(__file__).resolve()==CHILD:
    if os.getuid()!=65533 or os.geteuid()!=65533:raise SystemExit(3)
    sys.path.insert(0,str(CHILD.parent))

if __package__:
    from . import protected_recipient_service as service, protected_recipient_isolation as isolation, protected_recipient_root as root, protected_recipient_terminal as terminal
else:
    import protected_recipient_service as service
    import protected_recipient_isolation as isolation
    import protected_recipient_root as root
    import protected_recipient_terminal as terminal

BASE=Path('/opt/pb-stock-actuator')
ROOT=BASE/'root'
RUN=BASE/'run'
DATA=BASE/'data'
CONFIG=BASE/'config.toml'
SOCKET=Path('/run/pb-stock-actuator')
BROKER=SOCKET/'broker.sock'
PRIVATE=SOCKET/'private'
UNIT='pb-stock-actuator.service'
GROUP='/system.slice/'+UNIT
PROPS='MainPID,ActiveState,ControlGroup,InvocationID,LoadState'
ENV={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'}
require=service.require
SOURCES=('protected_stock_actuator.py','protected_recipient_service.py','protected_recipient_root.py','protected_recipient_isolation.py','protected_recipient_terminal.py')
STAGES=frozenset({'guard','identity_absent','identity_provision','identity_verified','provision','launch','child_identity','child_files','child_ipc','child_network','child_fds','child_stdio','child_ready','systemd_chdir','systemd_exec','systemd_group','systemd_user','systemd_namespace','systemd_namespace_missing_run','systemd_namespace_missing_shared','systemd_namespace_missing_kernel','systemd_namespace_missing_other','systemd_namespace_permission','systemd_namespace_invalid','systemd_privileges','systemd_seccomp','systemd_setup','systemd_child_exit','systemd_signal','systemd_timeout','systemd_unknown','unit_identity','observe_identity','observe_status','observe_cgroup','observe_namespaces','observe_mounts','mount_shape','mount_escaped','mount_duplicate','mount_stock_devices','mount_device_identity','mount_stock_shared','mount_stock_kernel','mount_stock_home','mount_stock_propagation','mount_unknown','mount_required','mount_flags_proc','mount_flags_dev','mount_flags_sys','mount_flags_other','mount_fs_types','observe_objects','observe_fds','observe_scratch','finish','terminal','cleanup','unknown'})
STAGE='unknown'
MOUNT_DIAGNOSTIC=None
MOUNT_DIAG_CAP=4096
MOUNT_DIAG_MAX_ROWS=32
MOUNT_DIAG_PREFIX=b'PB_B1_BOOT STOCK_MOUNT_DIAGNOSTIC '

def stage(value):
    global STAGE
    require(value in STAGES);STAGE=value

RESULT={'state':'stock_unit_preflight_observed','isolated_stock_unit':True,'private_sentinels_denied':True,
        'foreign_ipc_denied':True,'direct_ip_denied':True,'unexpected_fd_absent':True,
        'terminal_cleanup':True,'codex_startup_bound':False,'qualifies_recipient':False,'qualifies_product':False}


def argv():
    result=[part.replace(str(service.BASE),str(BASE)).replace(str(service.BROKER),str(BROKER)).replace(service.UNIT,UNIT)
            for part in service.fixed_launch_argv()]
    require(result[-1]==str(service.WRAPPER))
    result[-1]=str(CHILD)
    # v255 MountAPIVFS creates a fresh /run tmpfs (namespace.c mount_run).
    # It hides precreated RootDirectory targets. A mandatory inaccessible
    # entry beats systemd's automatic incoming/OS-release creating bind and
    # cannot mkdir its target. Use a fresh *only synthetic* backing, not
    # host /run; exact read-only bind beats the MOUNT_RUN fallback.
    index=next(i for i,item in enumerate(result) if item.startswith("--property=BindReadOnlyPaths="))
    result[index]+=" "+str(RUN)+":/run:norbind"
    # Stock systemd PrivateDevices binds these host-guest API filesystems
    # inside the private /dev. Do not expose those shared IPC objects.
    # v255 namespace.c orders exact child mounts after the parent and
    # MOUNT_INACCESSIBLE recursively unmounts/shadows the target.
    # v255 systemd.exec: '+' binds access directives to RootDirectory.
    # https://www.freedesktop.org/software/systemd/man/255/systemd.exec.html
    # https://raw.githubusercontent.com/systemd/systemd/v255/src/core/namespace.c
    # Unprefixed paths targeted the parent root; actual rev7 observed the
    # shared API mounts still rw. Inaccessible has highest duplicate
    # precedence in namespace.c; private propagation is explicit.
    result[3:3]=["--property=PrivateIPC=yes","--property=MountFlags=private",
                 "--property=ReadOnlyPaths=+/proc +/sys",
                 "--property=InaccessiblePaths="+" ".join("+"+path for path in sorted(_STOCK_BLOCKED))]
    return result


def unit():
    result=subprocess.run(['/usr/bin/systemctl','show',UNIT,'--property='+PROPS],env=ENV,stdin=subprocess.DEVNULL,
                          capture_output=True,timeout=3)
    require(result.returncode in (0,1) and 0<len(result.stdout)<=1024)
    rows={}
    for line in result.stdout.decode('ascii').splitlines():
        key,value=line.split('=',1);require(key not in rows);rows[key]=value
    require(set(rows)==set(PROPS.split(',')))
    return rows


def _failure_row(raw):
    # Fixed systemd status projection only. No freeform Result, path,
    # stdout/stderr, journal or environment is returned to the host.
    require(type(raw) is bytes and 0<len(raw)<=1024)
    rows={}
    for line in raw.decode('ascii').splitlines():
        key,value=line.split('=',1);require(key not in rows);rows[key]=value
    require(set(rows)=={"LoadState","ActiveState","InvocationID","Result","ExecMainCode","ExecMainStatus"})
    require(rows["LoadState"]=="loaded" and rows["ActiveState"]=="failed"
            and len(rows["InvocationID"])==32 and all(c in "0123456789abcdef" for c in rows["InvocationID"])
            and rows["InvocationID"]!="0"*32)
    return rows

def failure_stage(raw):
    rows=_failure_row(raw)
    if rows["Result"]=="timeout":return "systemd_timeout"
    if rows["Result"] in ("signal","core-dump"):return "systemd_signal"
    if rows["Result"]!="exit-code" or rows["ExecMainCode"]!="1":return "systemd_unknown"
    status=int(rows["ExecMainStatus"])
    return {200:"systemd_chdir",203:"systemd_exec",216:"systemd_group",217:"systemd_user",
            226:"systemd_namespace",227:"systemd_privileges",228:"systemd_seccomp",
            3:"systemd_child_exit"}.get(status,"systemd_setup" if 200<=status<=255 else "systemd_unknown")


def namespace_failure_detail(raw,invocation):
    # Stock v255 exec-invoke.c emits one entry with the error path/errno.
    # Keep it entirely guest-private. Only an exact invocation-bound,
    # root-origin record and fixed categories can refine the held stage.
    fallback="systemd_namespace"
    if (type(raw) is not bytes or not 0<len(raw)<=32768
            or not re.fullmatch(r"[0-9a-f]{32}",invocation) or invocation=="0"*32):
        return fallback
    matches=[]
    try:
        for line in raw.splitlines():
            if len(line)>8192:return fallback
            def unique(pairs):
                row=dict(pairs)
                if len(row)!=len(pairs):raise ValueError()
                return row
            row=json.loads(line,object_pairs_hook=unique)
            if type(row)is not dict or row.get("_UID")!="0":continue
            ids=[row[k] for k in ("INVOCATION_ID","_SYSTEMD_INVOCATION_ID") if k in row]
            if not ids or any(v!=invocation for v in ids):continue
            units=[row[k] for k in ("UNIT","_SYSTEMD_UNIT") if k in row]
            if UNIT not in units:continue
            message=row.get("MESSAGE")
            if type(message)is not str:continue
            if message.startswith(UNIT+": "):message=message[len(UNIT)+2:]
            if not message.startswith("Failed to set up mount namespacing"):continue
            match=re.fullmatch(r"Failed to set up mount namespacing(?:: (/[^:\r\n]*))?: (No such file or directory|Permission denied|Operation not permitted|Invalid argument)",message)
            if not match:return fallback
            path,error=match.groups()
            if error=="No such file or directory":
                detail=("missing_run" if path in _STOCK_BLOCKED_PROPAGATION else
                        "missing_shared" if path in _STOCK_SHARED else
                        "missing_kernel" if path in _STOCK_BLOCKED_KERNEL else "missing_other")
            elif error in ("Operation not permitted","Permission denied"):detail="permission"
            else:detail="invalid"
            matches.append("systemd_namespace_"+detail)
    except (ValueError,TypeError,KeyError,RecursionError):return fallback
    return matches[0] if len(matches)==1 else fallback


def observe_unit_failure():
    result=subprocess.run(["/usr/bin/systemctl","show",UNIT,
        "--property=LoadState,ActiveState,InvocationID,Result,ExecMainCode,ExecMainStatus"],env=ENV,
        stdin=subprocess.DEVNULL,capture_output=True,timeout=3)
    require(result.returncode==0)
    value=failure_stage(result.stdout)
    if value!="systemd_namespace":return value
    invocation=_failure_row(result.stdout)["InvocationID"]
    try:
        journal=subprocess.run(["/usr/bin/journalctl","--boot","--unit="+UNIT,"--no-pager",
            "--output=json","--lines=16","--output-fields=MESSAGE,_UID,UNIT,_SYSTEMD_UNIT,INVOCATION_ID,_SYSTEMD_INVOCATION_ID"],
            env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=2)
        if journal.returncode==0:return namespace_failure_detail(journal.stdout,invocation)
    except (OSError,subprocess.TimeoutExpired):pass
    return value


def absent(row):
    return row=={'MainPID':'0','ActiveState':'inactive','ControlGroup':'','InvocationID':'','LoadState':'not-found'} or row=={'MainPID':'0','ActiveState':'inactive','ControlGroup':'','InvocationID':'0'*32,'LoadState':'not-found'}


def child():
    stage("child_identity")
    require(Path(__file__).resolve()==CHILD and os.getuid()==os.geteuid()==os.getgid()==os.getegid()==service.UID
            and set(os.getgroups())<={service.UID} and not sys.argv[1:])
    stage('child_files')
    controller=Path('/opt/productbrain/controller.pid')
    pid=int(root.read_exact(controller,32,0))
    require(pid>1)
    for name in ('selected-db','excluded-db','owner-key'):
        service.negative_file(str(PRIVATE/name))
        service.negative_file('/proc/'+str(pid)+'/root'+str(PRIVATE/name))
    stage('child_ipc')
    service.negative_unix(str(SOCKET/'foreign.sock'));service.negative_unix('/run/dbus/system_bus_socket')
    stage("child_network")
    service.negative_ip(socket.AF_INET);service.negative_ip(socket.AF_INET6)
    stage('child_fds')
    for name in os.listdir('/proc/self/fd'):
        require(name.isdigit())
        if int(name)>2:require(not os.path.lexists('/proc/self/fd/'+name))
    stage("child_stdio")
    require(all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (0,1)))
    print('PB_STOCK_CHILD_READY',flush=True)
    require(sys.stdin.buffer.readline(32)==b'PB_STOCK_FINISH\n')
    print('PB_STOCK_CHILD_DONE',flush=True)



# Named stock device/kernel/home rows classify refusal only. Shared
# children may be admitted solely as exact inaccessible objects.
# systemd-v255 src/core/namespace.c: clone_device_node, mount_private_dev,
# protect_kernel_tunables_* and protect_home_yes_table.
_STOCK_DEVICES={"/dev/null":(1,3),"/dev/zero":(1,5),"/dev/full":(1,7),
                "/dev/random":(1,8),"/dev/urandom":(1,9),"/dev/tty":(5,0),"/dev/ptmx":(5,2)}
_STOCK_SHARED={"/dev/shm","/dev/mqueue","/dev/hugepages"}
# Exact rev7 observed kernel/propagation mounts. None is accepted as a
# live stock object: each must become the same inaccessible directory.
_STOCK_BLOCKED_KERNEL={"/sys/kernel/security","/sys/kernel/config","/sys/kernel/tracing",
                       "/sys/kernel/debug","/sys/fs/bpf","/sys/fs/fuse/connections","/sys/fs/pstore"}
_STOCK_BLOCKED_HOME={"/root"}
_STOCK_BLOCKED_PROPAGATION={"/run/systemd/incoming","/run/host/.os-release-stage"}
_STOCK_BLOCKED=_STOCK_SHARED|_STOCK_BLOCKED_KERNEL|_STOCK_BLOCKED_HOME|_STOCK_BLOCKED_PROPAGATION
_STOCK_WRITABLE=isolation.WRITABLE-({"/dev"}|_STOCK_BLOCKED)
_STOCK_KERNEL={"/proc/mtrr","/proc/timer_stats","/sys/fs/bpf","/sys/fs/selinux",
               "/sys/kernel/debug","/sys/kernel/tracing"}
_STOCK_HOME={"/home","/run/user","/root"}

_MOUNT_CATEGORY=frozenset(("dev","proc","sys","run","home","root","usr","data","tmp","var","other"))
_MOUNT_FS=frozenset(("tmpfs","devtmpfs","devpts","proc","sysfs","cgroup2","ext4","mqueue","hugetlbfs",
                     "securityfs","debugfs","tracefs","bpf","ramfs","overlay","other"))
_MOUNT_KNOWN=frozenset(("device","shared","kernel","home","propagation","credentials","unknown"))
# Hash only the mountpoint in this exact synthetic disposable service. Never
# include source paths, devices, mount IDs, options, raw names or content.
def mount_projection(raw):
    if type(raw)is not str or not 0<len(raw)<=isolation.MAX_PROC:return None
    points={};rows=[]
    for line in raw.splitlines():
        row=line.split()
        if row.count("-")!=1:return None
        sep=row.index("-")
        if sep<6 or len(row)!=sep+4:return None
        point=row[4];flags=frozenset(row[5].split(","))
        if not point.startswith("/") or point in points or ("ro" in flags)==("rw" in flags):return None
        points[point]=True
        if point in isolation.REQUIRED|isolation.OPTIONAL and point not in _STOCK_BLOCKED:continue
        category=point.split("/")[1] if point!="/" else "root"
        if category not in _MOUNT_CATEGORY:category="other"
        fs=row[sep+1] if row[sep+1] in _MOUNT_FS else "other"
        known=("device" if point in _STOCK_DEVICES else "shared" if point in _STOCK_SHARED
               else "kernel" if point in _STOCK_KERNEL|_STOCK_BLOCKED_KERNEL else "home" if point in _STOCK_HOME
               else "propagation" if point in _STOCK_BLOCKED_PROPAGATION
               else "credentials" if point=="/run/credentials/"+UNIT else "unknown")
        rows.append([hashlib.sha256(point.encode("utf-8")).hexdigest(),category,fs,"ro" if "ro" in flags else "rw",known])
    # Never truncate and pretend all unknown mounts were captured.
    if len(rows)>MOUNT_DIAG_MAX_ROWS:return None
    return sorted(rows)

def validate_mount_projection(value):
    require(type(value)is list and len(value)<=MOUNT_DIAG_MAX_ROWS)
    require(all(type(row)is list and len(row)==5 and type(row[0])is str and re.fullmatch(r"[a-f0-9]{64}",row[0])
                and type(row[1])is str and row[1] in _MOUNT_CATEGORY and type(row[2])is str and row[2] in _MOUNT_FS
                and row[3] in ("ro","rw") and type(row[4])is str and row[4] in _MOUNT_KNOWN for row in value))
    require(len({row[0] for row in value})==len(value) and value==sorted(value))
    return value

def mount_issue(raw,device_identity,inaccessible_identity):
    """Return one fixed failure category, never a raw path, object or claim.

    Unknown rows remain held. Only exact stock shared child mounts replaced
    by the independently pinned inaccessible directory may be admitted. Named device classification additionally
    requires the actual char-device major/minor from the observed process.
    """
    if type(raw)is not str or not 0<len(raw)<=isolation.MAX_PROC:return "mount_shape"
    points={}
    for line in raw.splitlines():
        row=line.split()
        if row.count("-")!=1:return "mount_shape"
        sep=row.index("-")
        if sep<6 or len(row)!=sep+4:return "mount_shape"
        point=row[4]
        if not point.startswith("/") or "\\" in point:return "mount_escaped"
        if point in points:return "mount_duplicate"
        flags=frozenset(row[5].split(","))
        if ("ro" in flags)==("rw" in flags):return "mount_shape"
        points[point]=(row[sep+1],flags,tuple(row[6:sep]))
    unexpected=set(points)-isolation.REQUIRED-isolation.OPTIONAL
    if unexpected-set(_STOCK_DEVICES)-_STOCK_BLOCKED-_STOCK_KERNEL-_STOCK_HOME:return "mount_unknown"
    devices=unexpected&set(_STOCK_DEVICES)
    if devices:
        try:
            if any(device_identity(path)!=_STOCK_DEVICES[path] for path in devices):return "mount_device_identity"
        except (OSError,ValueError):return "mount_device_identity"
    # Known stock device/kernel/home rows are NOT an allow-list. Reject
    # shared IPC exposure ahead of incidental device rows.
    # Exact actual rev7 paths must all be replaced with the *same* pinned
    # root-owned inaccessible directory, ro tmpfs, and no propagation
    # optional fields (shared/master/propagate_from or any unknown field).
    for expected,reason in ((_STOCK_SHARED,"mount_stock_shared"),(_STOCK_BLOCKED_KERNEL,"mount_stock_kernel"),
                            (_STOCK_BLOCKED_HOME,"mount_stock_home"),(_STOCK_BLOCKED_PROPAGATION,"mount_stock_propagation")):
        if not expected<=set(points):return reason
        try:
            if any(points[path][0]!="tmpfs" or "ro" not in points[path][1] or points[path][2]
                   or inaccessible_identity(path) is not True for path in expected):return reason
        except (OSError,ValueError):return reason
    if devices:return "mount_stock_devices"
    if unexpected&(_STOCK_KERNEL-_STOCK_BLOCKED):return "mount_stock_kernel"
    if unexpected&(_STOCK_HOME-_STOCK_BLOCKED):return "mount_stock_home"
    if not isolation.REQUIRED|{"/run"}<=set(points):return "mount_required"
    for point,(fs,flags,propagation) in points.items():
        # A private namespace must not receive a later bind through any
        # surviving shared/slave/master mount; only unbindable is stronger.
        if any(field!="unbindable" for field in propagation):return "mount_stock_propagation"
        if ("rw" in flags)!=(point in _STOCK_WRITABLE):
            if point=="/proc":return "mount_flags_proc"
            if point=="/dev":return "mount_flags_dev"
            if point=="/sys":return "mount_flags_sys"
            return "mount_flags_other"
    if (any(points[path][0] not in ("ext4","tmpfs") for path in ("/","/usr","/data","/run",isolation.BROKER,isolation.CONFIG))
            or points["/proc"][0]!="proc" or points["/dev"][0]!="tmpfs"):return "mount_fs_types"
    return None


def observe(pid,controller,expected):
    p=Path('/proc')/str(pid)
    # Independent stock UID/capabilities, process identity, exact cgroup and
    # actual mount namespace/root/object identities; no environment reads.
    stage("observe_identity")
    identity=isolation.proc_identity(p)
    require(identity[1]==isolation.pin(Path("/usr/bin/python3").stat()))
    stage('observe_status')
    isolation.status_projection(isolation.proc_text(p/'status'))
    stage('observe_cgroup')
    require(isolation.proc_text(p/'cgroup')=='0::'+GROUP+'\n')
    stage('observe_namespaces')
    require(all((p/'ns'/name).stat().st_ino!=(controller/'ns'/name).stat().st_ino for name in ('mnt','net','ipc')))
    stage('observe_mounts')
    raw=isolation.proc_text(p/'mountinfo')
    def device_identity(path):
        info=(p/'root'/path.lstrip('/')).lstat()
        if not stat.S_ISCHR(info.st_mode):raise service.Held()
        return os.major(info.st_rdev),os.minor(info.st_rdev)
    def inaccessible_identity(path):
        # Root of the signed disposable guest, not the real runner. Exact
        # stock inaccessible dir inode, mode000, root-owned, no symlink.
        source=Path("/run/systemd/inaccessible/dir").lstat()
        observed=(p/'root'/path.lstrip('/')).lstat()
        return (stat.S_ISDIR(source.st_mode) and stat.S_IMODE(source.st_mode)==0
                and source.st_uid==source.st_gid==0 and observed.st_uid==observed.st_gid==0
                and stat.S_IMODE(observed.st_mode)==0 and isolation.pin(source)==isolation.pin(observed))
    issue=mount_issue(raw,device_identity,inaccessible_identity)
    if issue is not None:
        global MOUNT_DIAGNOSTIC
        MOUNT_DIAGNOSTIC=mount_projection(raw)
        stage(issue);require(False)
    stage('observe_objects')
    # The /run root must be exactly the root-owned prevalidated synthetic
    # backing (not an API tmpfs or any shared guest runtime).
    observed_run=(p/"root/run").lstat()
    require(stat.S_ISDIR(observed_run.st_mode) and observed_run.st_uid==observed_run.st_gid==0
            and stat.S_IMODE(observed_run.st_mode)==0o755)
    for name,info in expected.items():
        require(isolation.pin((p/'root'/name.lstrip('/')).stat())==info)
    stage('observe_fds')
    require(set(os.listdir(p/'fd'))=={'0','1','2'})
    stage('observe_scratch')
    for name in ('/tmp','/var/tmp','/dev'):
        require(isolation.pin((p/'root'/name.lstrip('/')).stat())!=isolation.pin((controller/'root'/name.lstrip('/')).stat()))
    require(isolation.proc_identity(p)==identity)
    return identity


def read_marker(stream,deadline,expected):
    raw=bytearray()
    while time.monotonic()<deadline and len(raw)<=128:
        require(bool(select.select([stream],[],[],max(0,deadline-time.monotonic()))[0]))
        part=os.read(stream.fileno(),1)
        require(part)
        raw.extend(part)
        if part==b'\n':break
    if bytes(raw).startswith(b'PB_STOCK_CHILD_HELD '):
        value=bytes(raw)[len(b'PB_STOCK_CHILD_HELD '):].strip().decode('ascii')
        if value.startswith('child_') and value in STAGES:stage(value)
    require(bytes(raw)==expected+b'\n')



STOCK_IDENTITY="_pb_stock_probe"
STOCK_HOME="/nonexistent"
STOCK_SHELL="/usr/sbin/nologin"

def no_stock_process():
    # Called only in the authenticated disposable guest, never host-wide.
    # No process identity is logged. An inaccessible live row holds.
    rows=[p for p in Path("/proc").iterdir() if p.name.isascii() and p.name.isdigit()]
    require(len(rows)<=4096)
    for p in rows:
        try:
            info=isolation.proc_text(p/"status")
        except FileNotFoundError:
            continue
        fields={}
        for line in info.splitlines():
            key,_,value=line.partition(":")
            if key in {"Uid","Gid","Groups"}:
                require(key not in fields);fields[key]=value.split()
        require(set(fields)=={"Uid","Gid","Groups"} and len(fields["Uid"])==len(fields["Gid"])==4
                and all(v.isascii() and v.isdigit() for vals in fields.values() for v in vals))
        require(all(int(v)!=service.UID for vals in fields.values() for v in vals))

def provision_stock_identity():
    # Stock systemd resolves User= via NSS before entering RootDirectory.
    # Explicit absent numeric IDs cannot supply gid/home/shell in v255.
    # One locked, no-login system identity exists only in the discarded
    # signed guest overlay; no host account, credentials or recipient proof.
    # https://www.freedesktop.org/software/systemd/man/255/sysusers.d.html
    import pwd,grp,spwd
    stage("identity_absent")
    service.stock_guest_guard()
    require(Path(__file__).resolve()==SOURCE/"protected_stock_actuator.py"
            and not os.path.lexists(BASE) and not os.path.lexists(SOCKET)
            and absent(unit()) and not os.path.lexists(STOCK_HOME))
    for get,key in ((pwd.getpwnam,STOCK_IDENTITY),(pwd.getpwuid,service.UID),
                    (grp.getgrnam,STOCK_IDENTITY),(grp.getgrgid,service.UID),
                    (spwd.getspnam,STOCK_IDENTITY)):
        try:get(key)
        except KeyError:pass
        else:require(False)
    no_stock_process()
    stage("identity_provision")
    result=subprocess.run(["/usr/bin/systemd-sysusers","--inline",
        f"g {STOCK_IDENTITY} {service.UID}",
        f'u {STOCK_IDENTITY} {service.UID}:{service.UID} "Disposable stock probe" {STOCK_HOME} {STOCK_SHELL}'],
        env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,check=False)
    require(result.returncode==0)
    stage("identity_verified")
    user=pwd.getpwnam(STOCK_IDENTITY);group=grp.getgrnam(STOCK_IDENTITY)
    require(user==pwd.getpwuid(service.UID) and group==grp.getgrgid(service.UID)
            and user.pw_uid==user.pw_gid==group.gr_gid==service.UID and user.pw_name==group.gr_name==STOCK_IDENTITY
            and user.pw_dir==STOCK_HOME and user.pw_shell==STOCK_SHELL and not group.gr_mem
            and set(os.getgrouplist(STOCK_IDENTITY,service.UID))=={service.UID}
            and not os.path.lexists(STOCK_HOME))
    # The password field must be locked, not empty or a usable hash. Never emit it.
    locked=spwd.getspnam(STOCK_IDENTITY)
    require(locked.sp_namp==STOCK_IDENTITY and locked.sp_pwdp.startswith(("!","*")))
    no_stock_process()


def prepare_run_backing(path):
    """Fixed fresh guest-only backing; caller already passed stock guard."""
    root.create_directory(path,mode=0o755)
    for rel in ('systemd','systemd/incoming','host','host/.os-release-stage','productbrain-context'):
        root.create_directory(path/rel,mode=0o755)
    root.create_file(path/'productbrain-context/broker.sock',b'',0o444)
    root.root_directory(path)
    require(set(p.relative_to(path).as_posix() for p in path.rglob("*"))==
            {"systemd","systemd/incoming","host","host/.os-release-stage",
             "productbrain-context","productbrain-context/broker.sock"})
    return isolation.pin(path.lstat())


def run():
    # Signed verified caller executes only inside disposable no-NIC guest.
    stage("guard")
    service.stock_guest_guard()
    require(Path(__file__).resolve()==SOURCE/'protected_stock_actuator.py' and not os.path.lexists(BASE)
            and not os.path.lexists(SOCKET) and absent(unit()))
    for p in (Path('/opt'),Path('/run'),SOURCE):root.root_directory(p)
    require(not os.path.lexists(Path('/sys/fs/cgroup')/GROUP.lstrip('/')))
    provision_stock_identity()
    stage("provision")
    root.create_directory(BASE,mode=0o755);base_pin=isolation.pin(BASE.lstat())
    root.create_directory(SOCKET,mode=0o755);socket_pin=isolation.pin(SOCKET.lstat())
    root.create_directory(PRIVATE,mode=0o700)
    for name in ('selected-db','excluded-db','owner-key'):
        root.create_file(PRIVATE/name,b'fixed synthetic stock sentinel\n',0o400)
        require((PRIVATE/name).read_bytes()==b'fixed synthetic stock sentinel\n')
    root.create_directory(ROOT,mode=0o755)
    for name in ('usr','opt','run','data','dev','proc','sys','tmp','var','root'):
        root.create_directory(ROOT/name,mode=0o755)
    for name in ('bin','sbin','lib','lib64'):(ROOT/name).symlink_to('usr/'+name)
    root.create_directory(ROOT/'var/tmp',mode=0o755)
    # MountAPIVFS would hide any precreated ROOT/run children. Instead
    # provide these exact directories on our own separate RO backing bind.
    run_pin=prepare_run_backing(RUN)
    root.create_directory(ROOT/'opt/productbrain',mode=0o755)
    root.create_directory(DATA)
    for name in ('profile','project','tmp','run'):root.create_directory(DATA/name,service.UID,0o700)
    root.create_file(DATA/'profile/config.toml',b'',0o444)
    root.create_file(CONFIG,b'# inert stock diagnostic, no agent launched\n',0o444)
    root.create_file(ROOT/'opt/productbrain/controller.pid',str(os.getpid()).encode('ascii'),0o444)
    for name in SOURCES:
        code=root.read_exact(SOURCE/name,65536,0)
        root.create_file(ROOT/'opt/productbrain'/('stock_actuator.py' if name==SOURCES[0] else name),code,0o444)
    with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as broker, socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as foreign:
        broker.bind(str(BROKER));os.chown(BROKER,0,service.UID);BROKER.chmod(0o660);broker.listen(1)
        foreign.bind(str(SOCKET/'foreign.sock'));foreign.listen(1)
        require(stat.S_ISSOCK((SOCKET/'foreign.sock').lstat().st_mode))
        expected={name:isolation.pin(path.lstat()) for name,path in {'/':ROOT,'/usr':Path('/usr'),'/data':DATA,'/run':RUN,
            str(service.INNER_BROKER):BROKER,str(service.CONFIG):CONFIG}.items()}
        require(expected["/run"]==run_pin)
        stage("launch")
        process=subprocess.Popen(argv(),env=ENV,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True)
        # A timeout or any failure yields no positive receipt; outer guest
        # disposal is the only fallback, never unpinned unit kill/reuse.
        deadline=time.monotonic()+20
        stage('child_ready')
        try:read_marker(process.stdout,deadline,b'PB_STOCK_CHILD_READY')
        except Exception:
            if STAGE=='child_ready':
                try:stage(observe_unit_failure())
                except Exception:pass
            raise
        stage("unit_identity")
        row=unit();require(row['ActiveState']=='active' and row['ControlGroup']==GROUP and row['LoadState']=='loaded')
        pid=int(row['MainPID']);require(pid>1 and len(row['InvocationID'])==32)
        fd=os.pidfd_open(pid)
        try:
            identity=observe(pid,Path('/proc/self'),expected)
            require(unit()==row and not select.select([fd],[],[],0)[0] and isolation.proc_identity(Path('/proc')/str(pid))==identity)
            stage('finish')
            process.stdin.write(b'PB_STOCK_FINISH\n');process.stdin.flush();process.stdin.close()
            read_marker(process.stdout,deadline,b'PB_STOCK_CHILD_DONE')
            stage('terminal')
            require(process.wait(timeout=max(1,deadline-time.monotonic()))==0 and bool(select.select([fd],[],[],3)[0]))
            require(absent(unit()) and not os.path.lexists(Path('/sys/fs/cgroup')/GROUP.lstrip('/')))
        finally:os.close(fd);process.stdout.close()
    stage("cleanup")
    require(all(terminal.no_mounts(isolation.proc_text(Path('/proc/self/mountinfo')),path) for path in (BASE,SOCKET)))
    for name in ('selected-db','excluded-db','owner-key'):
        require((PRIVATE/name).read_bytes()==b'fixed synthetic stock sentinel\n')
    for path,pin in ((BASE,base_pin),(SOCKET,socket_pin)):
        parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:terminal.remove_tree(parent,path.name,pin,pin.dev,[0])
        finally:os.close(parent)
        require(not os.path.lexists(path))
    no_stock_process()
    return dict(RESULT)


if __name__=='__main__':
    try:
        if Path(__file__).resolve()==CHILD:child()
        else:print(json.dumps(run(),sort_keys=True,separators=(',',':')),flush=True)
    except Exception:
        if Path(__file__).resolve()==CHILD:
            if STAGE.startswith('child_') and STAGE in STAGES:print('PB_STOCK_CHILD_HELD '+STAGE,flush=True)
        else:
            row={'state':'held','stage':STAGE,'qualifies_recipient':False,'qualifies_product':False}
            if STAGE.startswith('mount_') and MOUNT_DIAGNOSTIC is not None:
                row['mount_projection']=validate_mount_projection(MOUNT_DIAGNOSTIC)
            print(json.dumps(row,sort_keys=True,separators=(',',':')),flush=True)
        raise SystemExit(3) from None
