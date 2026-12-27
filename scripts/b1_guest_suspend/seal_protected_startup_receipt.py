"""Bind existing actual offline Codex startup result to same-job pinned binary.

No process launch, model, account, network, or recipient qualification.
The caller executes the existing exact bounded startup characterization.
"""
import os
from pathlib import Path
import re
import stat
import sys

if __package__:
    from . import host,protected_recipient_root as root
else:
    import host
    import protected_recipient_root as root

RECEIPT_DIR="pb-protected-startup"
STAGES=frozenset({"guard","log_directory","log_file","projection","binary_path","lock_file","lock_shape","lock_wrapper","lock_wrapper_resolved","lock_wrapper_integrity","lock_wrapper_alias","lock_platform","lock_platform_resolved","lock_platform_integrity","binary_file","binary_file_identity","binary_file_links","binary_file_size","binary_file_descriptor","binary_file_stability","binary_elf","binary_digest","receipt_identity","receipt_write","unknown"})
STAGE="unknown"
BINARY_SIZE=None


def stage(value):
    global STAGE
    root.require(value in STAGES);STAGE=value


def projection(raw):
    row=root.decode(raw,4096)
    # Startup result is deliberately NOT isolation or full trace evidence.
    require=root.require
    require(type(row)is dict and set(row)=={"kind","qualifies_recipient","qualifies_product","confined",
                                           "complete_trace","state","call_categories","first_path_classes"})
    require(row["kind"]=="codex-startup-characterization" and row["state"]=="startup-observed"
            and all(row[k] is False for k in ("qualifies_recipient","qualifies_product","confined","complete_trace")))
    categories=row["call_categories"];paths=row["first_path_classes"]
    require(type(categories)is type(paths)is dict and 0<len(categories)<=32 and 0<len(paths)<=16
            and set(paths)=={"pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"}
            and all(type(k)is str and re.fullmatch(r"[a-z_]{1,64}",k) and type(v)is int and 0<=v<=1000000
                    for group in (categories,paths) for k,v in group.items())
            and sum(categories.values())>0 and set(categories)=={"file","process","network","memory","runtime","other","unparsed","resumed","signals_or_exits"})
    return row


def binary_size(value):
    global BINARY_SIZE
    root.require(type(value) is int and value>=0);BINARY_SIZE=value


def seal(log,expected_binary_sha):
    global BINARY_SIZE
    BINARY_SIZE=None
    stage("guard")
    host.guard()
    require=root.require
    require(re.fullmatch(r"[a-f0-9]{64}",expected_binary_sha))
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    stage("log_directory")
    log=Path(log);parent=log.parent
    info=parent.lstat()
    require(parent.resolve()==parent and parent.parent==runner and parent.name.startswith("pb-startup-receipt-")
            and info.st_uid==os.geteuid() and stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode)==0o700)
    stage("log_file")
    raw=root.read_exact(log,4096,os.geteuid())
    require(raw.endswith(b"\n") and raw.count(b"\n")==1)
    stage("projection")
    projection(raw[:-1])
    stage("binary_path")
    prefix=runner/root.PREFIX
    binary=prefix/root.BINARY
    require(os.environ.get("PB_CODEX_FIXTURE_EXE")==str(binary))
    stage("lock_file")
    root.lock_identity(root.read_exact(prefix/"package-lock.json",1024*1024,os.geteuid()),stage_observer=stage)
    stage("binary_file")
    image=root.read_exact(binary,root.service.MAX_BINARY,os.geteuid(),
                          stage_observer=lambda value:stage("binary_"+value),
                          size_observer=binary_size)
    stage("binary_elf")
    root.elf(image)
    stage("binary_digest")
    require(root.digest(image)==expected_binary_sha and root.pinned_binary(image,expected_binary_sha)==image)
    stage("receipt_identity")
    row={"candidate":os.environ["GITHUB_SHA"],"tree":host.git("rev-parse","HEAD^{tree}").decode().strip(),
         "run":os.environ["GITHUB_RUN_ID"],"attempt":os.environ["GITHUB_RUN_ATTEMPT"],
         "binary_sha256":expected_binary_sha,"state":"startup-observed","qualifies_recipient":False,"qualifies_product":False}
    data=root.canonical(row);sha=root.digest(data);require(root.startup_record(data,sha)==row)
    stage("receipt_write")
    directory=runner/RECEIPT_DIR;directory.mkdir(mode=0o700)
    file=directory/"receipt.json"
    with file.open("xb") as out:out.write(data)
    file.chmod(0o400)
    return sha


if __name__=="__main__":
    try:
        root.require(len(sys.argv)==3)
        print(seal(sys.argv[1],sys.argv[2]))
    except Exception:
        print("B1_PROTECTED_STARTUP_SEAL_HELD_STAGE="+STAGE,file=sys.stderr)
        # Exact public pinned package size is non-sensitive; only emit after
        # canonical owned regular single-link file identity passed and cap held.
        if STAGE=="binary_file_size" and BINARY_SIZE is not None:
            print("B1_PROTECTED_STARTUP_BINARY_SIZE_BYTES="+str(BINARY_SIZE),file=sys.stderr)
        raise SystemExit(1) from None
