"""Disabled disposable guest-only offline .deb installation witness.

No ordinary product route, no GUI launch, no host install, no provider or
network use. The caller must have authenticated exact source image and bundle.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import time
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

if __package__:
    from .gui_offline_bundle import *
else:
    from gui_offline_bundle import *

SERIAL="ProductBrain-B1-Suspend-Guest ds=nocloud"
ROOT=Path("/run/pb-gui-offline")
LABEL=Path("/dev/disk/by-label/PBGUI")
SOURCE=Path("/run/pb-suspend-preview/gui_offline_guest.py")


def command(args,*,timeout=15,env=None):
    return subprocess.run(args,capture_output=True,check=True,timeout=timeout,
                          env=env or {"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":"/tmp"}).stdout


def guest_guard():
    require(os.geteuid()==0 and Path("/sys/class/dmi/id/product_serial").read_text().strip()==SERIAL
            and {x.name for x in Path("/sys/class/net").iterdir()}=={"lo"}
            and Path(__file__).resolve()==SOURCE)
    require(command(["/usr/bin/systemd-detect-virt","--vm"],timeout=5).strip()==b"qemu")


@contextmanager
def mounted():
    guest_guard()
    ROOT.mkdir(mode=0o700)
    try:
        dev=LABEL.resolve(strict=True)
        info=dev.stat()
        require(re.fullmatch(r"/dev/vd[b-z]",str(dev)) and stat.S_ISBLK(info.st_mode)
                and command(["/usr/sbin/blockdev","--getro",str(dev)],timeout=5).strip()==b"1")
        command(["/usr/bin/mount","-t","iso9660","-o","ro,nodev,nosuid,noexec",str(dev),str(ROOT)],timeout=10)
        try:
            flags=os.statvfs(ROOT).f_flag
            require(all(flags&flag for flag in (os.ST_RDONLY,os.ST_NOEXEC,os.ST_NODEV,os.ST_NOSUID)))
            yield ROOT
        finally:
            command(["/usr/bin/umount",str(ROOT)],timeout=10)
    finally:ROOT.rmdir()


def unique_json(raw):
    def unique(pairs):
        value={}
        for key,item in pairs:
            require(key not in value);value[key]=item
        return value
    require(type(raw) is bytes and 0<len(raw)<=65536)
    return json.loads(raw,object_pairs_hook=unique)


def candidate_record(row):
    require(type(row) is dict and set(row)=={"file","name","version","arch","sha256","size","installed_kib","engine_sha256","engine_size","binary_sha256","binary_size"})
    require((row["name"],row["version"],row["arch"],row["file"])==("product-brain","0.0.3","amd64","candidate.deb"))
    require(all(type(row[k]) is str and SHA.fullmatch(row[k]) for k in ("sha256","engine_sha256","binary_sha256")))
    require(all(type(row[k]) is int and 0<row[k]<=MAX_PACKAGE for k in ("size","engine_size","binary_size")))
    require(type(row["installed_kib"]) is int and 0<row["installed_kib"]<=MAX_INSTALLED_KIB)
    return row


def package_metadata(path):
    raw=command(["/usr/bin/dpkg-deb","-f",str(path),"Package","Version","Architecture","Installed-Size","Depends","Pre-Depends"],timeout=10)
    records=list(deb822(raw));require(len(records)==1);row=records[0]
    key=identity(row);installed=row["Installed-Size"];require(installed.isdigit())
    # Actual dependency declarations used by apt, never substitute guesses.
    require(all(k not in row or type(row[k]) is str for k in ("Depends","Pre-Depends")))
    return key,int(installed)


def verified_bundle(root,expected_bundle,expected_base,expected_candidate,expected_engine,expected_image,temporary,now):
    require(all(type(x) is str and SHA.fullmatch(x) for x in (expected_bundle,expected_base,expected_candidate,expected_engine,expected_image)))
    raw_path=root/"bundle.json";require(digest(raw_path,65536)[0]==expected_bundle)
    manifest=unique_json(raw_path.read_bytes())
    require(type(manifest) is dict and set(manifest)=={"candidate","stock","indexes","base_sha256","image_sha256","status_sha256"}
            and manifest["base_sha256"]==expected_base and manifest["image_sha256"]==expected_image
            and type(manifest["status_sha256"])is str and SHA.fullmatch(manifest["status_sha256"]))
    candidate=candidate_record(manifest["candidate"])
    require(candidate["sha256"]==expected_candidate and candidate["engine_sha256"]==expected_engine)
    indexes=manifest["indexes"];require(type(indexes) is list and 0<len(indexes)<=6)
    descriptor={};names={"bundle.json","base.manifest","candidate.deb"}
    require(digest(root/"base.manifest",1024**2)[0]==expected_base)
    baseline=baseline_manifest((root/"base.manifest").read_bytes())
    for entry in indexes:
        require(type(entry) is dict and set(entry)=={"suite","component"})
        suite,component=entry["suite"],entry["component"]
        require(type(suite) is str and suite in SUITES and type(component) is str and component in COMPONENTS)
        key=suite+"-"+component;require(key not in descriptor)
        release=key+".inrelease";packages=key+".packages";names.update((release,packages))
        descriptor[key]=(root/release,root/packages,suite,component)
    stock=manifest["stock"];require(type(stock) is list and 0<len(stock)<=MAX_PACKAGES)
    for item in stock:
        require(type(item) is dict and type(item.get("sha256")) is str and SHA.fullmatch(item["sha256"])
                and item.get("file")==item["sha256"]+".deb")
        require(item["file"] not in names);names.add(item["file"])
    actual=list(root.iterdir());require(len(actual)==len(names) and {p.name for p in actual}==names)
    total=0
    for path in actual:
        info=path.lstat();require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and path.resolve()==path and info.st_nlink==1)
        total+=info.st_size
    require(total<=MAX_BUNDLE)
    parsed={}
    for key,(release,index,suite,component) in descriptor.items():
        selected={(entry["name"],entry["version"],entry["arch"]) for entry in stock if entry.get("index")==key}
        parsed[key]=stock_index(authenticated_index(release,index,suite,component,now,temporary),selected)
    stock_keys=exact_stock(stock,parsed)
    require(digest(root/"candidate.deb",MAX_PACKAGE)==(candidate["sha256"],candidate["size"]))
    require(package_metadata(root/"candidate.deb")==((candidate["name"],candidate["version"],candidate["arch"]),candidate["installed_kib"]))
    for item in stock:
        path=root/item["file"];require(digest(path,MAX_PACKAGE)==(item["sha256"],item["size"]))
        require(package_metadata(path)==((item["name"],item["version"],item["arch"]),item["installed_kib"]))
    require(candidate["installed_kib"]+sum(item["installed_kib"] for item in stock)<=MAX_INSTALLED_KIB)
    return baseline,exact_additions(baseline,stock_keys,(candidate["name"],candidate["version"],candidate["arch"])),candidate,stock,manifest["status_sha256"]


def query_status():
    raw=command(["/usr/bin/dpkg-query","-W","-f=${binary:Package}\t${Version}\t${Architecture}\t${db:Status-Abbrev}\n"],timeout=20)
    return installed_status(raw)


def verified_status(baseline,expected_status,path=Path("/var/lib/dpkg/status")):
    require(type(expected_status)is str and SHA.fullmatch(expected_status))
    info=digest(path,MAX_STATUS);require(info[0]==expected_status)
    raw=path.read_bytes()
    require((hashlib.sha256(raw).hexdigest(),len(raw))==info and digest(path,MAX_STATUS)==info)
    # Exact installed identities *and* actual metadata bytes, not package
    # names alone. Cloud-init changes are held, never silently accepted.
    return raw_status_identities(raw,baseline)


def install_offline(root,baseline,additions,candidate,stock,temporary,expected_status):
    before=verified_status(baseline,expected_status)
    require(query_status()==before)
    require(shutil.disk_usage("/").free >= (655360+sum(x["installed_kib"] for x in stock)+candidate["installed_kib"]+262144)*1024)
    lists=temporary/"lists";lists.mkdir()
    archives=temporary/"archives";archives.mkdir();(archives/"partial").mkdir()
    env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(temporary),"DEBIAN_FRONTEND":"noninteractive"}
    config,values=private_apt_config(temporary,Path("/dev/null"),lists,Path("/var/lib/dpkg/status"),archives);env["APT_CONFIG"]=str(config)
    validate_apt_dump(command(["/usr/bin/apt-config","dump"],env=env),values)
    common=["/usr/bin/apt-get","-o","Acquire::Retries=0","--no-download","--no-remove","--no-install-recommends"]
    paths=[str(root/"candidate.deb"),*(str(root/item["file"]) for item in stock)]
    simulated_plan(command([*common,"-s","install",*paths],timeout=60,env=env),additions)
    require(query_status()==before and verified_status(baseline,expected_status)==before)
    command([*common,"-y","install",*paths],timeout=180,env=env)
    require(not command(["/usr/bin/dpkg","--audit"],timeout=20,env=env).strip())
    require(query_status()=={**before,**additions})
    return candidate


def installed_identity(candidate):
    files=command(["/usr/bin/dpkg","-L","product-brain"]).decode("utf-8","strict").splitlines()
    engines=[Path(p) for p in files if p.endswith("/productbrain-engine")]
    require(len(engines)==1 and engines[0].is_absolute())
    binary=Path("/usr/bin/productbrain")
    require(str(binary) in files)
    for path,sha,size in ((engines[0],candidate["engine_sha256"],candidate["engine_size"]),
                         (binary,candidate["binary_sha256"],candidate["binary_size"])):
        info=path.lstat();require(info.st_uid==0 and info.st_mode&0o111 and not info.st_mode&0o022)
        require(digest(path,MAX_PACKAGE)==(sha,size))
    for path in ("/usr/bin/Xvfb","/usr/bin/xauth","/usr/bin/xdotool","/usr/bin/openbox","/usr/bin/xwininfo"):
        require(Path(path).is_file() and os.access(path,os.X_OK))
    command(["/usr/bin/python3","-I","-c","import pyatspi"],timeout=8)


MAX_DRIVER_OUTPUT=256*1024


def read_driver_output(proc,deadline,cap=MAX_DRIVER_OUTPUT):
    """Parent-owned bounded receipt stream; never change child file limits."""
    raw=bytearray()
    try:
        while True:
            remaining=deadline-time.monotonic();require(remaining>0)
            require(bool(select.select([proc.stdout],[],[],remaining)[0]))
            chunk=os.read(proc.stdout.fileno(),min(8192,cap+1-len(raw)))
            if not chunk:break
            raw.extend(chunk);require(len(raw)<cap)
        remaining=deadline-time.monotonic();require(remaining>0)
        require(proc.wait(timeout=remaining)==0 and 0<len(raw)<cap)
        return bytes(raw)
    finally:
        proc.stdout.close()


def stop_owned_driver(proc):
    # Only signal the live leader of the exclusively created process group.
    # If leader/identity is already gone, outer disposable QEMU teardown is
    # the safe cleanup boundary; never adopt or signal an unknown group.
    if proc.poll() is None:
        try:
            if os.getpgid(proc.pid)==proc.pid and os.getsid(proc.pid)==proc.pid:os.killpg(proc.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                if os.getpgid(proc.pid)==proc.pid and os.getsid(proc.pid)==proc.pid:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            proc.wait(timeout=5)


def launch_installed_first_use(candidate,preview,tree,driver_sha,driver_size):
    """Future explicitly reviewed guest caller, only after verified install.

    Separate from provisioning and whole-process traces. A failed child or
    surviving namespace/group is held; leave its private trees for outer
    disposable VM teardown, never treat forced termination as normal Quit.
    """
    guest_guard()
    require(type(preview) is str and re.fullmatch(r"[a-f0-9]{40}",preview) and
            type(tree) is str and re.fullmatch(r"[a-f0-9]{40}",tree) and SHA.fullmatch(driver_sha))
    driver=Path("/run/pb-suspend-preview/smoke_linux_ordinary_gui.py")
    require(digest(driver,MAX_PACKAGE)==(driver_sha,driver_size))
    installed_identity(candidate)
    launch_root=Path("/run/pb-gui-first-launch")
    exec_root=Path("/opt/pb-gui-first-launch-tmp")
    parent=exec_root.parent;info=parent.lstat()
    require(parent.resolve()==parent and stat.S_ISDIR(info.st_mode) and info.st_uid==0 and not info.st_mode&0o022 and
            not os.statvfs(parent).f_flag&os.ST_NOEXEC)
    # Exclusive new roots. No remount, no shared workspace, no host action.
    launch_root.mkdir(mode=0o755);launch_root.chmod(0o755)
    exec_root.mkdir(mode=0o700);os.chown(exec_root,65534,65534);exec_root.chmod(0o700)
    require(not os.statvfs(exec_root).f_flag&os.ST_NOEXEC)
    profile=launch_root/"profile";profile.mkdir(mode=0o700);os.chown(profile,65534,65534)
    for leaf in ("home","data","run","config","cache"):
        p=profile/leaf;p.mkdir(mode=0o700);os.chown(p,65534,65534);p.chmod(0o700)
    info=profile.lstat()
    record={"candidate":preview,"tree":tree,"binary_sha256":candidate["binary_sha256"],"binary_size":candidate["binary_size"],
            "driver_sha256":driver_sha,"driver_size":driver_size,"profile_devino":f"{info.st_dev:x}:{info.st_ino:x}"}
    marker=launch_root/"admission.json"
    with marker.open("x") as fp:fp.write(json.dumps(record,separators=(",",":"),sort_keys=True))
    marker.chmod(0o444)
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","LC_ALL":"C.UTF-8","TMPDIR":str(exec_root),"HOME":str(profile/"home"),
         "XDG_DATA_HOME":str(profile/"data"),"XDG_RUNTIME_DIR":str(profile/"run"),"XDG_CONFIG_HOME":str(profile/"config"),
         "XDG_CACHE_HOME":str(profile/"cache"),"PB_ORDINARY_GUI_SMOKE":"1","GTK_MODULES":"atk-bridge","NO_AT_BRIDGE":"0"}
    shell="""set -euo pipefail
openbox --sm-disable >/dev/null 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true; wait "$wm" 2>/dev/null || true' EXIT
available=false
for _ in {1..45}; do
  if ! kill -0 "$wm" 2>/dev/null; then break; fi
  if xprop -root _NET_SUPPORTING_WM_CHECK 2>/dev/null | grep -q 'window id # 0x[1-9a-f]'; then available=true; break; fi
  sleep .1
done
[[ "$available" == true ]]
/usr/bin/python3 /run/pb-suspend-preview/gui_first_launch_driver.py
"""
    argv=["/usr/bin/dbus-run-session","--","/usr/bin/xvfb-run","-a","-n","399","-e","/dev/null","-s","-screen 0 1280x900x24 -nolisten tcp","--","/bin/bash","-c",shell]
    proc=subprocess.Popen(argv,cwd=profile,env=env,user=65534,group=65534,extra_groups=[],stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,umask=0o077)
    try:raw=read_driver_output(proc,time.monotonic()+150)
    except BaseException:
        stop_owned_driver(proc)
        raise Held("guest GUI output or terminal held") from None
    try:os.killpg(proc.pid,0)
    except ProcessLookupError:pass
    else:raise Held("guest GUI process group still present")
    rows=[]
    for line in raw.decode("utf-8","strict").splitlines():
        if line.startswith("{"):rows.append(json.loads(line))
    expected={"state":"ordinary_empty_storage_observed","candidate":preview,"tree":tree,
              "zero_imported_sample_records":True,"quit_writer_released":True,"ordinary_reopen_empty":True,
              "provider_trace_observed":False,"owned_worker_trace_observed":False,"qualifies_product":False}
    require(len(rows)==1 and type(rows[0])is dict and set(rows[0])==set(expected)|{'private_trace_binding'})
    binding=rows[0].pop('private_trace_binding')
    require(rows==[expected] and all(type(rows[0][k])is type(v) for k,v in expected.items()))
    require(type(binding)is dict and set(binding)=={'driver_pid','product_pids'} and type(binding['driver_pid'])is int and binding['driver_pid']>1 and
            type(binding['product_pids'])is list and len(binding['product_pids'])==2 and all(type(pid)is int and pid>1 and pid!=binding['driver_pid'] for pid in binding['product_pids']))
    # Root leaves all private trees for outer guest teardown even on success;
    # the observer is not yet qualified to attest all child service processes.
    return {**expected,"private_trace_binding":binding}


def launch_installed_first_use_observed(candidate,preview,tree,driver_sha,driver_size):
    """Disabled integration hook; exact verified guest caller only.

    Must use the authenticated source manifest for all GUI/observer helpers.
    The observer inventories the same launch interval, but routes remain held.
    """
    guest_guard()
    if __package__:
        from .gui_first_launch_observer import observe
    else:
        from gui_first_launch_observer import observe
    return observe(lambda:launch_installed_first_use(candidate,preview,tree,driver_sha,driver_size))


def run(expected_bundle,expected_base,expected_candidate,expected_engine,expected_image,*,observed=None):
    guest_guard()
    # A signed, explicitly reviewed outer controller can select the exact
    # same-run observed GUI launch. The provisioning-only CLI stays unchanged.
    if observed is not None:
        require(type(observed) is dict and set(observed)=={"preview","tree","driver_sha","driver_size"}
                and all(type(observed[k]) is str and re.fullmatch(r"[a-f0-9]{40}",observed[k])
                        for k in ("preview","tree"))
                and type(observed["driver_sha"]) is str and SHA.fullmatch(observed["driver_sha"])
                and type(observed["driver_size"]) is int and 0<observed["driver_size"]<=MAX_PACKAGE)
        # Refuse a missing or changed source before provisioning the guest.
        driver=Path("/run/pb-suspend-preview/smoke_linux_ordinary_gui.py")
        require(digest(driver,MAX_PACKAGE)==(observed["driver_sha"],observed["driver_size"]))
    with tempfile.TemporaryDirectory(prefix="pb-gui-verify-",dir="/tmp") as folder:
        temp=Path(folder)
        with mounted() as root:
            baseline,additions,candidate,stock,status_sha=verified_bundle(root,expected_bundle,expected_base,expected_candidate,expected_engine,expected_image,temp,datetime.now(timezone.utc))
            install_offline(root,baseline,additions,candidate,stock,temp,status_sha)
            installed_identity(candidate)
    if observed is not None:
        witness=launch_installed_first_use_observed(candidate,**observed)
        require(type(witness) is dict and witness.get("state")=="ordinary_storage_and_syscall_window_observed_routes_held"
                and witness.get("qualifies_product") is False)
        # No ordinary acceptance nor claim that all provider/delegated paths
        # are classified. Raw traces remain inside the disposable guest.
        return witness
    return {"state":"guest_offline_install_observed","qualifies_product":False,"launch_observed":False,"trace_observed":False}


if __name__=="__main__":
    try:
        require(len(sys.argv)==6)
        print(json.dumps(run(*sys.argv[1:]),sort_keys=True),flush=True)
    except Exception:
        print('{"state":"held","qualifies_product":false,"launch_observed":false,"trace_observed":false}',flush=True)
        raise SystemExit(1) from None
