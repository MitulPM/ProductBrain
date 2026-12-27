"""Dedicated NIC-less GUI guest entry, separate from all S3/source gates."""
import base64
import hashlib
import os
from pathlib import Path
import stat
import sys
import json
import re
import subprocess

# Prevent local imports from mutating the exact root-owned seed inventory.
if __name__=="__main__":sys.dont_write_bytecode=True
SOURCE=Path('/run/pb-suspend-preview/gui_only_guest.py')
NAMES=frozenset({'gui_only_guest.py','gui_orchestration.py','gui_offline_bundle.py','pinned_ubuntu_keyring.py','gui_offline_guest.py',
                 'gui_first_launch_driver.py','gui_first_launch_storage.py','gui_first_launch_observer.py','negative_connect_control.py',
                 'tracefs_calibration.py','smoke_linux_ordinary_gui.py'})
SHA=re.compile(r'[0-9a-f]{64}\Z')
MARKER=b'PB_GUI_ONLY_RESULT '
TERMINAL=b'PB_GUI_ONLY_TERMINAL'


def require(ok):
    if not ok:raise ValueError("GUI-only guest held")


def guard():
    require(os.getuid()==os.geteuid()==0 and Path(__file__).resolve()==SOURCE)
    require(Path("/sys/class/dmi/id/product_serial").read_text().strip()=="ProductBrain-B1-Suspend-Guest ds=nocloud")
    require({p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
    check=subprocess.run(["/usr/bin/systemd-detect-virt","--vm"],capture_output=True,check=True,timeout=5,
                         env={"PATH":"/usr/bin:/bin","LANG":"C"})
    require(check.stdout.strip()==b"qemu")


def verify_exact(root,expected):
    info=root.lstat()
    require(root.resolve()==root and root==SOURCE.parent and stat.S_ISDIR(info.st_mode)
            and info.st_uid==0 and not info.st_mode&0o022 and type(expected)is str and SHA.fullmatch(expected))
    def read(name,limit):
        path=root/name;before=path.lstat()
        require(path.resolve()==path and stat.S_ISREG(before.st_mode) and before.st_uid==0 and before.st_nlink==1 and stat.S_IMODE(before.st_mode)==0o644 and 0<before.st_size<=limit)
        with path.open('rb') as f:
            opened=os.fstat(f.fileno());raw=f.read(limit+1);after=os.fstat(f.fileno())
        sig=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        require(sig(before)==sig(opened)==sig(after)==sig(path.lstat()) and len(raw)==before.st_size)
        return raw
    raw=read('manifest.json',65536);require(hashlib.sha256(raw).hexdigest()==expected)
    rows=json.loads(raw);require(type(rows)is list and len(rows)==len(NAMES))
    found={};total=0
    for row in rows:
        require(type(row)is list and len(row)==2 and type(row[0])is str and type(row[1])is str and row[0] in NAMES and row[0] not in found and SHA.fullmatch(row[1]))
        name,sha=row;data=read(name,3*1024**2-total);total+=len(data);require(hashlib.sha256(data).hexdigest()==sha);found[name]=sha
    require(set(found)==NAMES and set(p.name for p in root.iterdir())==NAMES|{'manifest.json'})
    return raw


def run(encoded,expected,source):
    guard()
    require(type(encoded)is str and 0<len(encoded)<=6000 and type(expected)is str and SHA.fullmatch(expected))
    raw=base64.b64decode(encoded,validate=True)
    require(0<len(raw)<=4096 and hashlib.sha256(raw).hexdigest()==expected)
    # Read and authenticate the exact source inventory before importing any
    # local payload helper. The expected digests came from verified seed args.
    manifest=verify_exact(SOURCE.parent,source)
    if __package__:
        from . import gui_orchestration as o,gui_offline_guest as gui
    else:
        import gui_orchestration as o
        import gui_offline_guest as gui
    gui.guest_guard();record=o.parse_admission(raw,expected)
    require(record['source_manifest_sha256']==source)
    o.payload_binding(manifest,record)
    witness=gui.run(record['bundle_sha256'],record['base_sha256'],record['package_sha256'],record['engine_sha256'],record['image_sha256'],observed={
        'preview':record['candidate'],'tree':record['tree'],'driver_sha':record['driver_sha256'],'driver_size':record['driver_size']})
    return {**o.validate_receipt(witness,record),'admission_sha256':expected}


if __name__=='__main__':
    try:
        require(len(sys.argv)==4)
        result=run(*sys.argv[1:])
        encoded=json.dumps(result,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
        sys.stdout.buffer.write(MARKER+encoded+b'\n'+TERMINAL+b'\n');sys.stdout.buffer.flush()
    except Exception:
        sys.stdout.buffer.write(MARKER+b'{"qualifies_product":false,"state":"held"}\n'+TERMINAL+b'\n');sys.stdout.buffer.flush();raise SystemExit(1) from None
