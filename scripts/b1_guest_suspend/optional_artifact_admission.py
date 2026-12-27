"""Narrow optional diagnostic after a completed known serializer-only AX failure.

Never changes a mandatory result. No raw log content is printed.
"""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re
import stat
import os
import sys

LOGS=("gui-ordinary.log","gui-legacy.log","gui-discovery.log","installed-local-connector.log",
      "installed-recovery.log","installer-rehearsal.log")
MISSING="PRODUCTBRAIN_ORDINARY_SERIALIZER_RECOVERY_PASS"
DUPLICATE="PRODUCTBRAIN_ORDINARY_PACKET_CITATION_PASS"
REQUIRED_LOG_MARKERS={
    "gui-ordinary.log":{"PRODUCTBRAIN_ORDINARY_PROJECT_SKILL_SETUP_PASS"},
    "installed-local-connector.log":{"PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_REVOKE_OWNER_PASS","PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_EXPIRY_OWNER_PASS"},
    "installed-recovery.log":{"PRODUCTBRAIN_INSTALLED_RECOVERY_TWO_WRITERS_PASS","PRODUCTBRAIN_INSTALLED_RECOVERY_CONFIGURATION_PASS"},
    "installer-rehearsal.log":{"PRODUCTBRAIN_INSTALLED_LOW_DISK_WORKSPACE_PRESERVED_PASS","PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS"},
}


def same_file(first,second):
    return (first.st_dev,first.st_ino,first.st_uid,first.st_mode,first.st_nlink,first.st_size,first.st_mtime_ns,first.st_ctime_ns)==(second.st_dev,second.st_ino,second.st_uid,second.st_mode,second.st_nlink,second.st_size,second.st_mtime_ns,second.st_ctime_ns)
FAILURE=re.compile(r'^Native independent phase failed: serializer-recovery: atspi_error: Method "Get".*interface "org\.freedesktop\.DBus\.Properties".*object /org/a11y/atspi/accessible/[0-9]+ does not exist$')
MARKER=re.compile(r"PRODUCTBRAIN_[A-Z0-9_]+_PASS")


def file_digest(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or not 0<info.st_size<=128*1024**2:
        raise ValueError("invalid retained artifact")
    with path.open("rb") as stream:
        if not same_file(info,os.fstat(stream.fileno())):raise ValueError("retained artifact replaced")
        value=hashlib.file_digest(stream,"sha256").hexdigest()
        if not same_file(info,os.fstat(stream.fileno())):raise ValueError("retained artifact changed")
    if not same_file(info,path.lstat()):raise ValueError("retained artifact changed")
    return value


def admitted(root,registry,package_hash,engine,engine_hash,package):
    if not re.fullmatch(r"[0-9a-f]{64}",package_hash) or not re.fullmatch(r"[0-9a-f]{64}",engine_hash):
        return False
    if file_digest(root/"candidate.deb")!=package_hash or file_digest(package)!=package_hash or file_digest(engine)!=engine_hash:
        return False
    data=json.loads(registry.read_text())
    expected=Counter(data["literal_markers"])
    if (data["schema"],data["gate"],len(expected),sum(expected.values()))!=(1,"full",111,111):
        return False
    if expected[MISSING]!=1 or expected[DUPLICATE]!=1:return False
    del expected[MISSING];expected[DUPLICATE]+=1
    seen=Counter();failure_lines=[]
    for name in LOGS:
        path=root/name;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or not 0<info.st_size<=32*1024**2:return False
        with path.open("r",errors="strict") as stream:
            if not same_file(info,os.fstat(stream.fileno())):return False
            lines=stream.read().splitlines()
            if not same_file(info,os.fstat(stream.fileno())):return False
        if not same_file(info,path.lstat()):return False
        markers=Counter(line for line in lines if MARKER.fullmatch(line))
        if any(markers[marker]!=1 for marker in REQUIRED_LOG_MARKERS.get(name,())):return False
        seen.update(markers)
        for row in lines:
            if ("Native independent phase failed:" in row or "Native independent phase failures:" in row
                    or row.startswith(("FAIL:","UNVERIFIED","Traceback"))):
                failure_lines.append((name,row))
    return (seen==expected and len(failure_lines)==2
            and all(name=="gui-ordinary.log" for name,_ in failure_lines)
            and any(FAILURE.fullmatch(row) for _,row in failure_lines)
            and sum(row=="Native independent phase failures: serializer-recovery" for _,row in failure_lines)==1)


if __name__=="__main__":
    try:
        root,registry,package_hash,engine,engine_hash,package=sys.argv[1:]
        if not admitted(Path(root),Path(registry),package_hash,Path(engine),engine_hash,Path(package)):raise ValueError()
    except (OSError,ValueError,KeyError,TypeError,UnicodeError):
        print("Optional packaged diagnostic admission held.")
        raise SystemExit(1) from None
    print("Optional packaged diagnostic admitted despite isolated mandatory serializer observation failure.")
