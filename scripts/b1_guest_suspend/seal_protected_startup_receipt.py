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


def seal(log,expected_binary_sha):
    host.guard()
    require=root.require
    require(re.fullmatch(r"[a-f0-9]{64}",expected_binary_sha))
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    log=Path(log);parent=log.parent
    info=parent.lstat()
    require(parent.resolve()==parent and parent.parent==runner and parent.name.startswith("pb-startup-receipt-")
            and info.st_uid==os.geteuid() and stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode)==0o700)
    raw=root.read_exact(log,4096,os.geteuid())
    require(raw.endswith(b"\n") and raw.count(b"\n")==1)
    projection(raw[:-1])
    prefix=runner/root.PREFIX
    binary=prefix/root.BINARY
    require(os.environ.get("PB_CODEX_FIXTURE_EXE")==str(binary))
    root.lock_identity(root.read_exact(prefix/"package-lock.json",1024*1024,os.geteuid()))
    image=root.elf(root.read_exact(binary,root.service.MAX_BINARY,os.geteuid()))
    require(root.digest(image)==expected_binary_sha)
    row={"candidate":os.environ["GITHUB_SHA"],"tree":host.git("rev-parse","HEAD^{tree}").decode().strip(),
         "run":os.environ["GITHUB_RUN_ID"],"attempt":os.environ["GITHUB_RUN_ATTEMPT"],
         "binary_sha256":expected_binary_sha,"state":"startup-observed","qualifies_recipient":False,"qualifies_product":False}
    data=root.canonical(row);sha=root.digest(data);require(root.startup_record(data,sha)==row)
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
        print("Protected startup receipt held.",file=sys.stderr)
        raise SystemExit(1) from None
