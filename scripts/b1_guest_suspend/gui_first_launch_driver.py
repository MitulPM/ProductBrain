"""Disposable stock guest ordinary first-launch UI + exact storage witness.

No provider tracing claim. Never called by the production app or current CI.
The future root provisioning caller must first verify the installed package
and write the exact root-owned one-use admission marker.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import fcntl

ROOT=Path("/run/pb-gui-first-launch")
PROFILE=ROOT/"profile"
ADMISSION=ROOT/"admission.json"
BINARY=Path("/usr/bin/productbrain")
SOURCE=Path("/run/pb-suspend-preview/gui_first_launch_driver.py")
DRIVER=Path("/run/pb-suspend-preview/smoke_linux_ordinary_gui.py")
UID=65534
SHA=re.compile(r"[0-9a-f]{64}")


class Held(ValueError):pass


def require(ok):
    if not ok:raise Held("ordinary guest launch held")


def verified_file(path,expected_sha,expected_size):
    info=path.lstat()
    require(path.resolve()==path and stat.S_ISREG(info.st_mode) and info.st_uid==0 and info.st_nlink==1
            and not info.st_mode&0o022 and info.st_size==expected_size and 0<info.st_size<=128*1024**2)
    with path.open("rb") as fp:
        opened=os.fstat(fp.fileno());require((opened.st_dev,opened.st_ino)==(info.st_dev,info.st_ino))
        sha=hashlib.file_digest(fp,"sha256").hexdigest()
        after=os.fstat(fp.fileno())
    require((after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)==
            (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns) and sha==expected_sha)


def admission():
    require(os.geteuid()==UID and os.getegid()==UID and Path(__file__).resolve()==SOURCE
            and {p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
    root=ROOT.lstat();info=ADMISSION.lstat()
    require(ROOT.resolve()==ROOT and stat.S_ISDIR(root.st_mode) and root.st_uid==0 and root.st_gid==0 and stat.S_IMODE(root.st_mode)==0o755)
    require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o444 and info.st_nlink==1 and 0<info.st_size<=2048)
    def unique(pairs):
        value={}
        for key,entry in pairs:
            require(key not in value);value[key]=entry
        return value
    record=json.loads(ADMISSION.read_text(),object_pairs_hook=unique)
    require(type(record)is dict and set(record)=={"candidate","tree","binary_sha256","binary_size","driver_sha256","driver_size","profile_devino"})
    require(all(type(record[k])is str and re.fullmatch(r"[0-9a-f]{40}",record[k]) for k in ("candidate","tree")))
    require(all(type(record[k])is str and SHA.fullmatch(record[k]) for k in ("binary_sha256","driver_sha256")))
    require(all(type(record[k])is int and 0<record[k]<=128*1024**2 for k in ("binary_size","driver_size")))
    p=PROFILE.lstat()
    require(PROFILE.resolve()==PROFILE and stat.S_ISDIR(p.st_mode) and p.st_uid==UID and p.st_gid==UID and stat.S_IMODE(p.st_mode)==0o700
            and record["profile_devino"]==f"{p.st_dev:x}:{p.st_ino:x}" and Path.cwd()==PROFILE)
    for key,leaf in (("HOME","home"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache")):
        target=PROFILE/leaf;inode=target.lstat()
        require(os.environ.get(key)==str(target) and target.resolve()==target and stat.S_ISDIR(inode.st_mode) and inode.st_uid==UID and stat.S_IMODE(inode.st_mode)==0o700)
    require(os.environ.get("PB_ORDINARY_GUI_SMOKE")=="1" and re.fullmatch(r":[0-9]+(?:\.0)?",os.environ.get("DISPLAY",""))
            and os.environ.get("DBUS_SESSION_BUS_ADDRESS","").startswith("unix:") and Path(os.environ.get("XAUTHORITY","")).is_file())
    verified_file(BINARY,record["binary_sha256"],record["binary_size"])
    verified_file(DRIVER,record["driver_sha256"],record["driver_size"])
    return record


def owner_stopped(workspace):
    require(not (workspace/".productbrain.owner.json").exists())
    path=workspace/".productbrain.writer";fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        info=os.fstat(fd);require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(fd,fcntl.LOCK_UN)
    finally:os.close(fd)


def run():
    record=admission()
    # Exact source, not a mocked desktop or product debug route.
    sys.path.insert(0,str(DRIVER.parent))
    import smoke_linux_ordinary_gui as driver
    from gui_first_launch_storage import verify_empty
    import pyatspi
    from gi.repository import GLib
    pyatspi.setTimeout(1200,4000)
    workspace=PROFILE/"data/org.productbrain.desktop/workspace-v1"
    runtime=PROFILE/"run/productbrain"
    require(not workspace.exists() and not runtime.exists() and not (PROFILE/"data/.productbrain-draft-smoke").exists())
    ui=driver.Desktop(pyatspi,GLib.Error)
    verify_startup=driver.autostart_sentinel(PROFILE)
    with driver.launched(BINARY,PROFILE) as first:
        window,keyboard=driver.enter(ui,first,sample_paths=(workspace,runtime))
        driver.inspect_default_background(ui,first,window,keyboard)
        for label in driver.FIELDS:
            field=ui.wait(first,lambda:ui.field(window,label),"Exact empty editor field unavailable")
            require(not ui.value(field).strip())
        require(ui.button(window,"Review saved case",enabled=True) is None)
        identity=verify_empty(workspace,owner_live=True)
        verify_startup()
        ui.activate(first,window,keyboard,"Quit")
        require(first.wait(timeout=9)==0)
    owner_stopped(workspace);require(verify_empty(workspace,owner_live=False)==identity);verify_startup()
    with driver.launched(BINARY,PROFILE) as second:
        window,keyboard=driver.enter(ui,second)
        require(verify_empty(workspace,owner_live=True)==identity)
        driver.inspect_default_background(ui,second,window,keyboard)
        ui.activate(second,window,keyboard,"Quit")
        require(second.wait(timeout=9)==0)
    owner_stopped(workspace);require(verify_empty(workspace,owner_live=False)==identity);verify_startup()
    # Private root-owned driver log only; observer strips before projection.
    # These bind the actual two authenticated window process identities.
    return {"state":"ordinary_empty_storage_observed","candidate":record["candidate"],"tree":record["tree"],
            "zero_imported_sample_records":True,"quit_writer_released":True,"ordinary_reopen_empty":True,
            "provider_trace_observed":False,"owned_worker_trace_observed":False,"qualifies_product":False,
            "private_trace_binding":{"driver_pid":os.getpid(),"product_pids":[first.pid,second.pid]}}


if __name__=="__main__":
    try:
        require(len(sys.argv)==1)
        print(json.dumps(run(),sort_keys=True),flush=True)
    except Exception:
        print('{"state":"held","qualifies_product":false}',flush=True)
        raise SystemExit(1) from None
