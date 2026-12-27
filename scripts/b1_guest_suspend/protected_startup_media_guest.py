"""Signed source guest read-only pinned startup transfer witness.

No executable copied or invoked, no grant and no protected recipient proof.
"""
import os
from pathlib import Path
import subprocess
import stat
import re

if __package__:
    from . import protected_recipient_root as root, protected_recipient_service as service
else:
    import protected_recipient_root as root
    import protected_recipient_service as service

ENV={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"}
require=root.require
STAGES=frozenset({"guard","device","mount","manifest","startup","lock","files","unmount","unknown"})
STAGE="unknown"

def stage(value):
    global STAGE
    require(value in STAGES);STAGE=value


def validate(media,expected,candidate,tree,run,attempt,lock_sha):
    stage("manifest")
    require({p.name for p in media.iterdir()}==root.FILES|{"manifest.json","startup.json","package-lock.json"})
    data=root.read_exact(media/"manifest.json",root.MAX_MANIFEST,0)
    row=root.manifest(data,expected)
    require(tuple(row[k] for k in ("candidate","tree","run","attempt"))==(candidate,tree,run,attempt))
    stage("startup")
    startup=root.startup_record(root.read_exact(media/"startup.json",2048,0),row["startup_sha256"])
    stage("lock")
    lock=root.read_exact(media/"package-lock.json",1024*1024,0)
    require(root.digest(lock)==lock_sha and root.lock_identity(lock))
    stage("files")
    files={name:root.read_exact(media/name,service.MAX_BINARY if name=="codex" else root.MAX_SOURCE,0) for name in root.FILES}
    require(root.payload_record(startup,files)==row and root.pinned_binary(files["codex"],startup["binary_sha256"])==files["codex"])
    return True


def readback(expected,candidate,tree,run,attempt,lock_sha):
    stage("guard")
    service.stock_guest_guard()
    require(Path(__file__).resolve()==Path("/run/pb-suspend-preview/protected_startup_media_guest.py"))
    media=root.MEDIA
    require(not os.path.lexists(media))
    stage("device")
    device=Path("/dev/disk/by-label/PBRECIPIENT").resolve(strict=True)
    require(stat.S_ISBLK(device.stat().st_mode) and re.fullmatch(r"/dev/vd[b-z]",str(device)))
    ro=subprocess.run(["/usr/sbin/blockdev","--getro",str(device)],env=ENV,stdin=subprocess.DEVNULL,
                      capture_output=True,timeout=5,check=True)
    require(ro.stdout.strip()==b"1")
    media.mkdir(mode=0o700)
    mounted=False
    try:
        stage("mount")
        subprocess.run(["/usr/bin/mount","-t","iso9660","-o","ro,nodev,nosuid,noexec",str(device),str(media)],
                       env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=True)
        mounted=True
        root.mounted_media()
        require(validate(media,expected,candidate,tree,run,attempt,lock_sha))
    finally:
        previous=STAGE;stage("unmount")
        if mounted:
            subprocess.run(["/usr/bin/umount",str(media)],env=ENV,stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=True)
        media.rmdir()
        stage(previous)
    require(not os.path.lexists(media))
    return True
