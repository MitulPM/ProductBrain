"""Privileged disposable-guest fault boundary, never an ordinary activation.

Only two fixed unmarked ordinary owner paths, with root-pinned process/job
identity, can wait at a selected existing operation boundary. No result, clock,
lease or authority is changed. Missing marker is the normal production path.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

ROOT=Path("/run/pb-suspend-ordinary")
WORKSPACES={key:Path(f"/run/pb-suspend-packaged/ordinary-{key}/org.productbrain.desktop/workspace-v1") for key in ("A","B")}
PHASES={"A":"postcomplete","B":"postclaim"}
SERIAL="ProductBrain-B1-Suspend-Guest ds=nocloud"
UID=65534
_USED={}
_FIELDS={"workspace","incarnation","pid","start","job","phase"}


def require(value):
    if not value:raise ValueError("Disposable suspend barrier unavailable.")


def _unique(rows):
    value={}
    for key,item in rows:
        require(key not in value);value[key]=item
    return value


def _shape(raw):
    value=json.loads(raw,object_pairs_hook=_unique)
    require(type(value) is dict and set(value)==set(PHASES)|{"guest"} and value["guest"]==SERIAL)
    for name in PHASES:
        entry=value[name]
        require(type(entry) is dict and set(entry)==_FIELDS and entry["phase"]==PHASES[name]
                and type(entry["pid"]) is int and entry["pid"]>1
                and type(entry["start"]) is int and entry["start"]>0)
        for field,pattern in (("workspace",r"[0-9a-f]+:[0-9a-f]+"),("incarnation",r"[0-9a-f]{32}"),("job",r"build-find-[0-9a-f]{64}")):
            require(type(entry[field]) is str and re.fullmatch(pattern,entry[field]))
    require(value["A"]["pid"]!=value["B"]["pid"] and value["A"]["workspace"]!=value["B"]["workspace"]
            and value["A"]["job"]!=value["B"]["job"])
    return value


def _trusted(info,kind,mode,gid=0):
    require(kind(info.st_mode) and info.st_uid==0 and info.st_gid==gid and stat.S_IMODE(info.st_mode)==mode)


def _same(a,b):
    return (a.st_dev,a.st_ino)==(b.st_dev,b.st_ino)


def _fixed_descriptor(root):
    # Workspace service retains this authenticated owner directory descriptor.
    # Direct paths and generic symlinks never arm a barrier.
    match=re.fullmatch(r"/proc/self/fd/(0|[1-9][0-9]{0,9})",str(root))
    if match is None:return None
    fd=int(match.group(1))
    try:target=os.readlink(root)
    except OSError:return None
    for name,path in WORKSPACES.items():
        if target==str(path):return name,fd,path
        if target==str(path)+" (deleted)":raise ValueError("Disposable suspend barrier unavailable.")
    return None


def _verify_descriptor(fd,path):
    descriptor=Path(f"/proc/self/fd/{fd}")
    info=os.fstat(fd)
    current=path.lstat()
    require(os.readlink(descriptor)==str(path) and path.resolve(strict=True)==path
            and stat.S_ISDIR(info.st_mode) and stat.S_ISDIR(current.st_mode)
            and info.st_uid==UID and current.st_uid==UID
            and stat.S_IMODE(info.st_mode)==stat.S_IMODE(current.st_mode)==0o700
            and _same(info,current))
    return info


def _owner_matches(entry,approval,ident,fd,path):
    info=_verify_descriptor(fd,path)
    workspace=f"{info.st_dev:x}:{info.st_ino:x}"
    start=int(Path("/proc/self/stat").read_text().rsplit(")",1)[1].split()[19])
    require(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID
            and workspace==entry["workspace"] and approval.workspace_binding==hashlib.sha256(workspace.encode("ascii")).hexdigest()[:32]
            and entry["incarnation"]==approval.session and entry["job"]==ident
            and entry["pid"]==os.getpid() and entry["start"]==start)
    # The genuine ordinary owner must not have the existing fixture marker.
    try:(path.parent.parent/".productbrain-draft-smoke").lstat()
    except FileNotFoundError:pass
    else:raise ValueError("Disposable suspend barrier unavailable.")


def arm(approval,ident):
    selection=_fixed_descriptor(approval.root)
    if selection is None:return None
    name,workspace_fd,path=selection
    try:directory=os.open(ROOT,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    except FileNotFoundError:return None
    try:
        try:fd=os.open("marker.json",os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=directory)
        except FileNotFoundError:return None
        with os.fdopen(fd,"rb") as stream:
            _trusted(Path("/run").lstat(),stat.S_ISDIR,0o755)
            _trusted(os.fstat(directory),stat.S_ISDIR,0o755)
            info=os.fstat(stream.fileno())
            _trusted(info,stat.S_ISREG,0o444)
            require(info.st_nlink==1 and 0<info.st_size<=4096)
            raw=stream.read(4097)
            require(len(raw)==info.st_size and _same(info,os.stat("marker.json",dir_fd=directory,follow_symlinks=False)))
        # Root controller positively verifies exact DMI/QEMU before publishing
        # this immutable marker. DMI serial itself is root-readable on stock
        # Linux; do not change its permissions or bypass that prerequisite.
        require({p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
        entry=_shape(raw)[name]
        _owner_matches(entry,approval,ident,workspace_fd,path)
        key=(name,entry["incarnation"],ident)
        if key in _USED:
            require(_USED[key]=="released")
            return None
        return Barrier(name,key,entry,workspace_fd,path)
    finally:os.close(directory)


class Barrier:
    def __init__(self,name,key,entry,workspace_fd,path):
        self.name,self.key,self.entry=name,key,entry
        self.workspace_fd,self.path=workspace_fd,path

    def _check_workspace(self):
        info=_verify_descriptor(self.workspace_fd,self.path)
        require(f"{info.st_dev:x}:{info.st_ino:x}"==self.entry["workspace"])

    def at(self,phase):
        if phase!=self.entry["phase"]:return
        require(self.key not in _USED)
        _USED[self.key]="consumed"
        self._check_workspace()
        awake=time.monotonic()+15
        boot=time.clock_gettime(time.CLOCK_BOOTTIME)+100
        def tick():
            require(time.monotonic()<awake and time.clock_gettime(time.CLOCK_BOOTTIME)<boot)
        directory=os.open(ROOT,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
        readers=[]
        def fifo(suffix,flags):
            file=self.name+"."+suffix
            before=os.stat(file,dir_fd=directory,follow_symlinks=False)
            _trusted(before,stat.S_ISFIFO,0o660,UID)
            require(before.st_nlink==1)
            while True:
                tick()
                try:fd=os.open(file,flags|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=directory)
                except OSError as exc:
                    # Only ready-writer not yet connected; retry bounded.
                    if flags==os.O_WRONLY and exc.errno==errno.ENXIO:
                        time.sleep(.01);continue
                    raise
                readers.append(fd)
                require(_same(before,os.fstat(fd)))
                _trusted(os.fstat(fd),stat.S_ISFIFO,0o660,UID)
                return fd
        try:
            _trusted(os.fstat(directory),stat.S_ISDIR,0o755)
            release=fifo("release",os.O_RDONLY)
            ready=fifo("ready",os.O_WRONLY)
            tick();require(os.write(ready,b"R")==1)
            readers.remove(ready);os.close(ready)
            received=False
            while True:
                tick()
                try:part=os.read(release,2)
                except BlockingIOError:part=None
                if part:
                    require(not received and part==b"C");received=True
                elif part==b"" and received:
                    break
                time.sleep(.01)
            self._check_workspace()
            _USED[self.key]="released"
        finally:
            for fd in readers:os.close(fd)
            os.close(directory)
