"""Exact same-job native example compilation receipt, disabled by default.

No cargo invocation here. A reviewed wrapper must first pass actual offline
Rust tests/build under existing time limits. Receipt is private to one hosted
draft job and cannot confer product monitoring acceptance.
"""
import hashlib
import os
from pathlib import Path
import re
import stat
import sys

if __package__:
    from . import host,native_logind_transport as t
else:
    import host
    import native_logind_transport as t

FIELDS={"candidate","tree","source_sha256","binary_sha256","binary_size","run","attempt","kind"}
KIND="offline_native_example_tests_and_build"
ROOT_NAME="pb-native-gio-compile"
BINARY="desktop/src-tauri/target/release/examples/b1_logind_preflight"


class CompileHeld(t.Held):
    def __init__(self,stage):
        self.stage=stage if stage in {"scope","budget","working_source","binary_binding","receipt","command"} else "command"
        super().__init__("native preflight compile held")


def stage(name,operation):
    try:return operation()
    except CompileHeld:raise
    except Exception:raise CompileHeld(name) from None


def require(ok):
    t.require(ok)


def canonical(row):
    require(type(row)is dict and set(row)==FIELDS and row["kind"]==KIND)
    require(all(type(row[k])is str and re.fullmatch(r"[a-f0-9]{40}",row[k]) for k in ("candidate","tree")))
    require(all(type(row[k])is str and re.fullmatch(r"[a-f0-9]{64}",row[k]) for k in ("source_sha256","binary_sha256")))
    require(all(type(row[k])is str and re.fullmatch(r"[1-9][0-9]{0,19}",row[k]) for k in ("run","attempt")))
    require(type(row["binary_size"])is int and 0<row["binary_size"]<=t.CAP)
    return t.canonical(row)


def decode(raw,expected):
    import json
    require(type(raw)is bytes and 0<len(raw)<=2048 and hashlib.sha256(raw).hexdigest()==expected)
    def unique(rows):
        value={}
        for key,item in rows:
            require(key not in value);value[key]=item
        return value
    try:row=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,UnicodeError):raise t.Held("native compile receipt held") from None
    require(canonical(row)==raw)
    return row


def budget(start,now):
    # Keep the existing mandatory result, ordinary optional minimum 600s,
    # 255s reserve and separate compile cap 90s. No job limit relaxation.
    require(type(start)is type(now)is int and 0<=start<=now)
    return 64*60-(now-start)>=600+255+90


def source_digest_exact(read_committed,read_working):
    def checked(path):
        raw=read_committed(path)
        require(type(raw)is bytes and read_working(path)==raw)
        return raw
    return t.source_digest(checked)


def exact_source(candidate):
    # Cargo compiles the working tree, not Git objects. Bind both before
    # test/build and again before sealing actual evidence. Generated engine,
    # node_modules and Cargo target remain explicitly ignored build outputs.
    require(not host.git("diff","--name-only","HEAD","--").strip()
            and not host.git("ls-files","--others","--exclude-standard").strip())
    def working(path):
        file=host.ROOT/path;info=file.lstat()
        require(file.resolve()==file and stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid()
                and info.st_nlink==1 and 0<info.st_size<=4*1024**2)
        return file.read_bytes()
    return source_digest_exact(lambda path:host.git("show",candidate+":"+path),working)


def guard():
    def scope():
        require(os.environ.get("PB_B1_NATIVE_GIO_COMPILE_REVIEWED")=="1"
                and os.environ.get("PB_OPTIONAL_MANDATORY_OUTCOME")=="success")
        host.guard()
    stage("scope",scope)
    def check_budget():
        start=os.environ.get("PB_NATIVE_JOB_START_SECONDS","")
        require(start.isascii() and start.isdigit())
        now=int(Path("/proc/uptime").read_text().split()[0].split(".")[0])
        require(budget(int(start),now))
    stage("budget",check_budget)
    def source():
        candidate=os.environ["GITHUB_SHA"]
        require(host.git("rev-parse","HEAD").decode().strip()==candidate)
        exact_source(candidate)
    stage("working_source",source)


def path_root():
    root=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(root.is_absolute() and root.stat().st_uid==os.geteuid())
    return root/ROOT_NAME


def exact_binding():
    candidate=os.environ["GITHUB_SHA"]
    tree=host.git("rev-parse","HEAD^{tree}").decode().strip()
    require(host.git("rev-parse","HEAD").decode().strip()==candidate)
    source=stage("working_source",lambda:exact_source(candidate))
    file=host.ROOT/BINARY
    info=file.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
            and 0<info.st_size<=t.CAP and info.st_mode&0o022==0)
    with file.open("rb") as stream:digest=hashlib.file_digest(stream,"sha256").hexdigest()
    t.bind_binary(file,digest,info.st_size,owner=os.geteuid())
    return {"candidate":candidate,"tree":tree,"source_sha256":source,"binary_sha256":digest,
            "binary_size":info.st_size,"run":os.environ["GITHUB_RUN_ID"],"attempt":os.environ["GITHUB_RUN_ATTEMPT"],"kind":KIND}


def seal():
    # Budget admission was before compilation. Recheck exact hosted context;
    # the outer wrapper owns its actual 90-second deadline.
    require(os.environ.get("PB_B1_NATIVE_GIO_COMPILE_REVIEWED")=="1"
            and os.environ.get("PB_OPTIONAL_MANDATORY_OUTCOME")=="success")
    host.guard()
    row=stage("binary_binding",exact_binding);data=canonical(row);root=path_root()
    root.mkdir(mode=0o700)
    require(root.resolve()==root and root.stat().st_uid==os.geteuid() and stat.S_IMODE(root.stat().st_mode)==0o700)
    receipt=root/"receipt.json"
    with receipt.open("xb") as stream:stream.write(data)
    receipt.chmod(0o400)
    print(hashlib.sha256(data).hexdigest())


def validate(expected, candidate,tree,source,binary,size):
    root=path_root();info=root.lstat();file=root/"receipt.json"
    require(root.resolve()==root and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
            and stat.S_IMODE(info.st_mode)==0o700)
    before=file.lstat()
    require(file.resolve()==file and stat.S_ISREG(before.st_mode) and before.st_uid==os.geteuid()
            and before.st_nlink==1 and stat.S_IMODE(before.st_mode)==0o400 and 0<before.st_size<=2048)
    with file.open("rb") as stream:
        opened=os.fstat(stream.fileno());raw=stream.read(2049);after=os.fstat(stream.fileno())
    identity=lambda item:(item.st_dev,item.st_ino,item.st_size,item.st_mode,item.st_uid,item.st_mtime_ns,item.st_ctime_ns)
    require(identity(before)==identity(opened)==identity(after)==identity(file.lstat()))
    row=decode(raw,expected)
    require(row=={"candidate":candidate,"tree":tree,"source_sha256":source,"binary_sha256":binary,
                 "binary_size":size,"run":os.environ["GITHUB_RUN_ID"],"attempt":os.environ["GITHUB_RUN_ATTEMPT"],"kind":KIND})
    return row


if __name__=="__main__":
    try:
        if sys.argv[1:]==["--admit"]:guard()
        elif sys.argv[1:]==["--seal"]:seal()
        else:raise CompileHeld("command")
    except Exception as exc:
        reason=exc.stage if isinstance(exc,CompileHeld) else "receipt"
        print("B1_NATIVE_GIO_COMPILE_HELD_STAGE="+reason,file=sys.stderr)
        raise SystemExit(1) from None
