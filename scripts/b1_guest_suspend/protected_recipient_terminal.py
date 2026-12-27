"""Disabled terminal cleanup for the exact disposable protected recipient.

No real service or filesystem operation in tests. Forced stop is never a
positive terminal receipt. Exact original root/socket pins, no mounts and
actual pidfd/cgroup termination precede bounded descriptor-relative deletion.
"""
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import time

if __package__:
    from . import protected_recipient_service as service, protected_recipient_isolation as isolation
else:
    import protected_recipient_service as service
    import protected_recipient_isolation as isolation

REVIEWED_TERMINAL=False
ENV={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"}
GROUP=Path("/sys/fs/cgroup")/isolation.CGROUP.lstrip("/")
MAX_ENTRIES=2048
MAX_DEPTH=16


def require(ok):service.require(ok)


def unit_terminal(raw,invocation):
    require(type(raw) is bytes and 0<len(raw)<=1024 and re.fullmatch(r"[a-f0-9]{32}",invocation))
    try:
        rows={}
        for line in raw.decode("ascii").splitlines():
            key,value=line.split("=",1);require(key not in rows);rows[key]=value
        require(set(rows)=={"MainPID","ActiveState","ControlGroup","InvocationID","LoadState"}
                and rows["MainPID"]=="0" and rows["ActiveState"]=="inactive"
                and rows["ControlGroup"] in ("",isolation.CGROUP)
                and rows["LoadState"] in ("loaded","not-found")
                and rows["InvocationID"] in (invocation,"","0"*32))
        if rows["LoadState"]=="not-found":
            require(rows["ControlGroup"]=="" and rows["InvocationID"] in ("","0"*32))
        return True
    except (ValueError,UnicodeError):raise service.Held("Protected recipient terminal identity held.") from None


def unit_absent(raw):
    require(type(raw) is bytes and 0<len(raw)<=1024)
    # Exact absent unit only, no reuse/overwrite of a previous service.
    rows={}
    try:
        for line in raw.decode("ascii").splitlines():
            key,value=line.split("=",1);require(key not in rows);rows[key]=value
        require(rows.get("InvocationID") in ("","0"*32))
        return unit_terminal(raw,"a"*32) and rows["LoadState"]=="not-found"
    except (ValueError,UnicodeError,KeyError):raise service.Held("Protected recipient prelaunch held.") from None


def verify_unit_absent():
    require(REVIEWED_TERMINAL is True)
    result=subprocess.run(["/usr/bin/systemctl","show",service.UNIT,
        "--property=MainPID,ActiveState,ControlGroup,InvocationID,LoadState"],env=ENV,
        stdin=subprocess.DEVNULL,capture_output=True,timeout=3)
    require(result.returncode in (0,1) and unit_absent(result.stdout))
    require(not os.path.lexists(GROUP))
    return True


def cgroup_empty(raw):
    require(type(raw) is str and 0<len(raw)<=128)
    rows={}
    for line in raw.splitlines():
        key,value=line.split(" ");require(key not in rows);rows[key]=value
    require(rows=={"populated":"0","frozen":"0"})
    return True


def no_mounts(raw,base):
    require(type(raw) is str and 0<len(raw)<=isolation.MAX_PROC)
    prefix=str(base)
    for line in raw.splitlines():
        row=line.split()
        require(len(row)>9 and row[4].startswith("/") and row.count("-")==1)
        # Linux mountinfo octal escapes; fail closed on ambiguity rather
        # than missing a nested mount through an escaped pathname.
        point=row[4]
        require("\\" not in point)
        require(point!=prefix and not point.startswith(prefix+"/"))
    return True


def terminal_receipt(*,launcher_code,launcher_terminal,main_terminal,helper_terminal,
                     forced,unit_inactive,cgroup_terminal,root_removed,socket_removed):
    require(type(launcher_code) is int and launcher_code==0
            and forced is False and all(value is True for value in (launcher_terminal,main_terminal,
            helper_terminal,unit_inactive,cgroup_terminal,root_removed,socket_removed)))
    return {"normal_stdin_close":True,"launcher_exit_zero":True,"main_terminal":True,
            "helper_terminal":True,"cgroup_empty":True,"root_removed":True,"socket_removed":True,
            "forced_cleanup":False,"qualifies_recipient":False,"qualifies_product":False}


def wait_pidfds(fds,deadline):
    require(type(fds) is tuple and len(fds)==3 and len(set(fds))==3 and all(type(fd) is int and fd>=0 for fd in fds))
    pending=set(fds)
    while pending and time.monotonic()<deadline:
        ready=select.select(list(pending),[],[],max(0,deadline-time.monotonic()))[0]
        pending.difference_update(ready)
    require(not pending)


def group_pin():
    for p in (Path("/sys/fs/cgroup"),GROUP.parent):
        info=p.lstat();require(p.resolve(strict=True)==p and stat.S_ISDIR(info.st_mode) and info.st_uid==0)
    info=GROUP.lstat()
    require(GROUP.resolve(strict=True)==GROUP and stat.S_ISDIR(info.st_mode) and info.st_uid==0)
    return isolation.pin(info)


def group_terminal(expected):
    for p in (Path("/sys/fs/cgroup"),GROUP.parent):
        info=p.lstat();require(p.resolve(strict=True)==p and stat.S_ISDIR(info.st_mode) and info.st_uid==0)
    try:info=GROUP.lstat()
    except FileNotFoundError:return True
    require(GROUP.resolve(strict=True)==GROUP and isolation.pin(info)==expected)
    raw=isolation.proc_text(GROUP/"cgroup.events")
    require(cgroup_empty(raw) and isolation.pin(GROUP.lstat())==expected)
    return True


def verify_unit(invocation):
    raw=subprocess.run(["/usr/bin/systemctl","show",service.UNIT,
        "--property=MainPID,ActiveState,ControlGroup,InvocationID,LoadState"],env=ENV,
        stdin=subprocess.DEVNULL,capture_output=True,timeout=3,check=True).stdout
    return unit_terminal(raw,invocation)


def remove_tree(parent,name,expected,device,counter,depth=0):
    """Fixed root-only teardown; no follow, no cross-device, bounded inventory."""
    require(depth<=MAX_DEPTH and name not in ("",".","..") and "/" not in name)
    info=os.stat(name,dir_fd=parent,follow_symlinks=False)
    require(isolation.pin(info)==expected and info.st_dev==device and stat.S_ISDIR(info.st_mode))
    fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)
    try:
        require(isolation.pin(os.fstat(fd))==expected)
        # Snapshot one directory only; no arbitrary path reads.
        names=os.listdir(fd)
        counter[0]+=len(names);require(counter[0]<=MAX_ENTRIES)
        for child in names:
            require(child not in ("",".","..") and "/" not in child)
            current=os.stat(child,dir_fd=fd,follow_symlinks=False)
            pin=isolation.pin(current)
            require(current.st_dev==device and current.st_uid in (0,service.UID))
            if stat.S_ISDIR(current.st_mode):
                remove_tree(fd,child,pin,device,counter,depth+1)
            else:
                # Regular/symlink/socket only; no device/FIFO or multi-link
                # object cleanup, unknown inventory holds the guest.
                require((stat.S_ISREG(current.st_mode) and current.st_nlink==1)
                        or stat.S_ISLNK(current.st_mode) or (stat.S_ISSOCK(current.st_mode) and current.st_nlink==1))
                require(isolation.pin(os.stat(child,dir_fd=fd,follow_symlinks=False))==pin)
                os.unlink(child,dir_fd=fd)
        require(not os.listdir(fd) and isolation.pin(os.fstat(fd))==expected)
    finally:os.close(fd)
    require(isolation.pin(os.stat(name,dir_fd=parent,follow_symlinks=False))==expected)
    os.rmdir(name,dir_fd=parent)


def cleanup_root(receipt,listener):
    require(REVIEWED_TERMINAL is True)
    service.stock_guest_guard()
    require(set(receipt["cleanup_pins"])=={"base","broker_parent"})
    pins=receipt["pins"];expected=lambda value:isolation.Pin(*value)
    require(no_mounts(isolation.proc_text(Path("/proc/self/mountinfo")),service.BASE))
    for path,pin in ((service.BASE,receipt["cleanup_pins"]["base"]),(service.ROOT,pins["/"]),
                     (service.DATA,pins["/data"]),(service.CONFIG_SOURCE,pins[str(service.CONFIG)]),
                     (service.BROKER,pins[str(service.INNER_BROKER)]),
                     (service.BROKER.parent,receipt["cleanup_pins"]["broker_parent"])):
        require(path.resolve(strict=True)==path and isolation.pin(path.lstat())==expected(pin))
    require(listener.getsockname()==str(service.BROKER) and
            not select.select([listener],[],[],0)[0])
    # Close the sole owned listener; unlink only the exact original socket.
    listener.close()
    parent=os.open(service.BROKER.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        require(isolation.pin(os.fstat(parent))==expected(receipt["cleanup_pins"]["broker_parent"]))
        name=service.BROKER.name
        require(isolation.pin(os.stat(name,dir_fd=parent,follow_symlinks=False))==expected(pins[str(service.INNER_BROKER)]))
        os.unlink(name,dir_fd=parent)
    finally:os.close(parent)
    require(not os.path.lexists(service.BROKER))
    require(no_mounts(isolation.proc_text(Path("/proc/self/mountinfo")),service.BASE))
    parent=os.open(service.BASE.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        base=expected(receipt["cleanup_pins"]["base"])
        require(os.fstat(parent).st_uid==0)
        remove_tree(parent,service.BASE.name,base,base.dev,[0])
    finally:os.close(parent)
    require(not os.path.lexists(service.BASE))
    return True
