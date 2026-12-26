"""Informational hosted-only synthetic capability trial. Never an acceptance gate.

No ProductBrain install, grant, model, provider, account, real canary, or network
destination is used. Never run this in the local development sandbox.
"""
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile

MAX_OUTPUT = 128 * 1024
SYNTHETIC = b"productbrain synthetic capability\n"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "LANG": "C"}
BRANCH = "feat/ordinary-product-understanding"
TOOLS = {name:Path("/usr/bin") / name for name in ("bwrap", "strace", "dash", "readlink", "ldd", "python3", "cc")}
NS = ("mnt", "pid", "net", "ipc", "user")


def is_trial(env):
    expected = {"GITHUB_ACTIONS":"true", "RUNNER_OS":"Linux", "RUNNER_ARCH":"X64",
                "GITHUB_EVENT_NAME":"pull_request", "GITHUB_BASE_REF":"develop",
                "GITHUB_HEAD_REF":BRANCH, "PB_HOST_CAPABILITY_TRIAL":"1"}
    return all(env.get(k) == v for k,v in expected.items())


def stock(path):
    """Only root-owned, non-writable stock binaries/libraries in runtime dirs."""
    try:
        resolved=path.resolve(strict=True)
        info=resolved.stat()
        return (resolved.is_relative_to("/usr") and stat.S_ISREG(info.st_mode)
                and info.st_uid==0 and not info.st_mode & 0o022)
    except OSError:
        return False


def run(args, root, *, timeout=8, data=b""):
    # No environment, directory or input from the repo/owner session.
    # Kill only our newly created process group on any deadline.
    with TemporaryFile(dir=root) as out, TemporaryFile(dir=root) as err:
        process=subprocess.Popen([str(item) for item in args], cwd=root,
            env={**ENV,"HOME":str(root),"TMPDIR":str(root)}, stdin=subprocess.PIPE,
            stdout=out, stderr=err, start_new_session=True)
        try:
            process.communicate(data,timeout=timeout)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                raise RuntimeError("Capability trial owned process did not reap.")
            return "timeout",b""
        if out.tell()>MAX_OUTPUT or err.tell()>MAX_OUTPUT:
            return "oversized",b""
        # Never forward arbitrary tool errors or output.
        out.seek(0)
        return ("ok" if process.returncode==0 else "refused"),out.read(MAX_OUTPUT+1)


def dependencies(binary, root):
    """Resolve only individually mounted trusted distro ELF dependencies."""
    if not stock(binary) or not stock(TOOLS["ldd"]):
        return None
    state, output=run([TOOLS["ldd"],binary],root,timeout=3)
    if state!="ok":
        return None
    found=set()
    for row in output.decode("ascii",errors="strict").splitlines():
        row=row.strip()
        if row.startswith("linux-vdso.so"):
            continue
        match=re.fullmatch(r"(?:[A-Za-z0-9_.+-]+ => )?(/[A-Za-z0-9_./+-]+) \(0x[0-9a-fA-F]+\)",row)
        if not match:
            return None
        lib=Path(match.group(1))
        if not (lib.is_relative_to("/lib") or lib.is_relative_to("/lib64")
                or lib.is_relative_to("/usr/lib")) or ".." in lib.parts or not stock(lib):
            return None
        found.add(lib)
    return found if found else None


def namespace_probe(root):
    detail={"tool_available":stock(TOOLS["bwrap"]), "state":"unavailable",
            "selected_read":False,"unselected_hidden":False,
            "private_ipc":False,"namespace_distinct":False}
    if not detail["tool_available"]:
        return detail
    shell,link=TOOLS["dash"],TOOLS["readlink"]
    a,b=dependencies(shell,root),dependencies(link,root)
    if not a or not b:
        detail["state"]="dependency-unverified";return detail
    selected=root/"selected.txt";selected.write_bytes(SYNTHETIC)
    hidden=root/"not-selected.txt";hidden.write_bytes(SYNTHETIC)
    try:
        before={name:os.readlink("/proc/self/ns/"+name) for name in NS}
    except OSError:
        detail["state"]="namespace-unavailable";return detail
    # Bound program and file mounts only, not /usr, host home, checkout or /run.
    args=[TOOLS["bwrap"],"--unshare-user","--unshare-pid","--unshare-net",
          "--unshare-ipc","--unshare-uts","--die-with-parent","--new-session",
          "--clearenv","--setenv","PATH","/bin","--setenv","LC_ALL","C",
          "--proc","/proc","--dev","/dev","--tmpfs","/tmp",
          "--ro-bind",shell,"/bin/sh","--ro-bind",link,"/bin/readlink",
          "--ro-bind",selected,"/selected.txt","--chdir","/"]
    for lib in sorted(a|b):
        args.extend(("--ro-bind",lib.resolve(strict=True),lib))
    program="""set -eu
IFS= read -r value < /selected.txt
[ "$value" = 'productbrain synthetic capability' ] || exit 21
printf 'selected=1\n'
if (IFS= read -r unused < "$1") 2>/dev/null; then exit 22; fi
printf 'hidden=1\n'
IFS= read -r value
[ "$value" = 'productbrain synthetic capability' ] || exit 23
printf 'channel=1\n'
for name in mnt pid net ipc user; do
  printf '%s=%s\n' "$name" "$(/bin/readlink /proc/self/ns/$name)"
done"""
    state, output=run([*args,"--","/bin/sh","-c",program,"probe",hidden],root,data=SYNTHETIC)
    detail["state"]=state
    if state!="ok":
        return detail
    rows=output.decode("ascii",errors="strict").splitlines()
    if len(rows)!=3+len(NS) or len(set(rows))!=len(rows):
        detail["state"]="inconclusive";return detail
    values=dict(line.split("=",1) for line in rows if "=" in line)
    if set(values)!={"selected","hidden","channel",*NS}:
        detail["state"]="inconclusive";return detail
    detail.update(selected_read=values["selected"]=="1",unselected_hidden=values["hidden"]=="1",
                  private_ipc=values["channel"]=="1",
                  namespace_distinct=all(re.fullmatch(n+r":\[[0-9]+\]",values[n])
                                         and values[n]!=before[n] for n in NS))
    detail["state"]="observed" if all(detail[k] for k in ("selected_read","unselected_hidden","private_ipc","namespace_distinct")) else "inconclusive"
    return detail


def trace_diagnostics(root):
    """Exact trace control and fixed count/reason diagnostics, no raw rows."""
    files=sorted(root.glob("call.*"))
    counts={"files":min(len(files),9),"normal_exits":0,"successful_spawns":0,
            "successful_execs":0,"socket_pairs":0,"sends":0,"receives":0}
    report={"reason":"uninspected","counts":counts,"unexpected_class":"none"}
    def reject(reason,classification="none"):
        report.update(reason=reason,unexpected_class=classification)
        return None,report
    def increment(key):
        counts[key]=min(32,counts[key]+1)
    def call_class(row):
        # Only these fixed classes may leave memory. Never emit a decoded
        # address, argument, FD, path, PID, syscall text, or arbitrary label.
        match=re.match(r"([a-z0-9_]+)\(",row)
        label=match.group(1) if match else ""
        expected={"socketpair","sendto","recvfrom"}
        metadata={"getsockname","getpeername","getsockopt","setsockopt"}
        other={"socket","connect","bind","listen","accept","accept4","sendmsg",
               "recvmsg","sendmmsg","recvmmsg","shutdown"}
        if label in expected:return "expected-socket-call-shape"
        if label in metadata:return "socket-metadata"
        if label in other:return "other-network-call"
        return "other"
    if len(files)!=2:
        return reject("trace-file-count")
    traces={}
    for item in files:
        if not re.fullmatch(r"call\.[0-9]+",item.name) or item.is_symlink() or not item.is_file():
            return reject("trace-file-identity")
        if not 0<item.stat().st_size<=MAX_OUTPUT:
            return reject("trace-file-size")
        try:
            rows=item.read_text(encoding="ascii",errors="strict").splitlines()
        except (UnicodeError,OSError):
            return reject("trace-file-unreadable")
        if len(rows)>2048:
            return reject("trace-row-count")
        if not rows or rows[-1]!="+++ exited with 0 +++":
            return reject("normal-exit-missing")
        increment("normal_exits")
        if any("<unfinished ...>" in row or "resumed>" in row or "strace:" in row
               or "killed by" in row for row in rows):
            return reject("incomplete-or-detached")
        pid=int(item.suffix[1:])
        if pid in traces:
            return reject("trace-file-identity")
        traces[pid]=rows
    spawns=[(pid,int(m.group(1))) for pid,rows in traces.items() for row in rows
            if (m:=re.match(r"(?:clone3?|fork|vfork)\(.*\s+=\s+([1-9][0-9]*)$",row))]
    counts["successful_spawns"]=min(32,len(spawns))
    if len(spawns)!=1:
        return reject("spawn-count")
    if set(spawns[0])!=set(traces):
        return reject("spawn-identity")
    parent,child=spawns[0]
    recognized_process=re.compile(r"(?:execve|execveat|clone3?|fork|vfork|wait4|waitid|exit|exit_group)\(")
    pairs=[];sends=[];receives=[]
    for pid,rows in traces.items():
        successes=sum(bool(re.match(r"execve\(",r) and re.search(r"\s+=\s+0$",r)) for r in rows)
        counts["successful_execs"]=min(32,counts["successful_execs"]+successes)
        if successes!=1:
            return reject("exec-count")
        for row in rows:
            if recognized_process.match(row) or row.startswith(("--- SIGCHLD ","+++ exited with 0 +++")):
                continue
            if pid!=child:
                return reject("unexpected-parent-call",call_class(row))
            if m:=re.fullmatch(r"socketpair\(AF_UNIX, SOCK_STREAM\|SOCK_CLOEXEC, 0, \[([0-9]+), ([0-9]+)\]\)\s+=\s+0",row):
                pairs.append(tuple(map(int,m.groups())));increment("socket_pairs")
            elif m:=re.fullmatch(r'sendto\(([0-9]+), "x", 1, 0, NULL, 0\)\s+=\s+1',row):
                sends.append(int(m.group(1)));increment("sends")
            elif m:=re.fullmatch(r'recvfrom\(([0-9]+), "x", 1, 0, NULL, NULL\)\s+=\s+1',row):
                receives.append(int(m.group(1)));increment("receives")
            elif re.fullmatch(r"socketpair\(AF_UNIX, SOCK_STREAM\|SOCK_CLOEXEC, 0, \[\.\.\.\]\)\s+=\s+0",row):
                return reject("socketpair-array-abbreviated","expected-socket-call-shape")
            else:
                classification=call_class(row)
                if classification=="socket-metadata":
                    metadata=re.match(r"(getsockname|getpeername|getsockopt|setsockopt)\(([0-9]+),",row)
                    report["metadata_call"]=metadata.group(1) if metadata else "unparsed"
                    report["metadata_pair_end"]=(
                        "first" if metadata and len(pairs)==1 and int(metadata.group(2))==pairs[0][0]
                        else "second" if metadata and len(pairs)==1 and int(metadata.group(2))==pairs[0][1]
                        else "not_matched")
                    report["metadata_status"]=(
                        "success" if re.search(r"\)\s+=\s+0$",row)
                        else "error" if re.search(r"\)\s+=\s+-1 [A-Z][A-Z0-9_]*\b",row)
                        else "unparsed")
                return reject("unexpected-child-call",classification)
    matched=(len(pairs)==1 and pairs[0][0]!=pairs[0][1]
             and sends==[pairs[0][0]] and receives==[pairs[0][1]])
    report["reason"]="complete" if matched else "socket-correspondence"
    return {"child_followed":True,"local_socket_observed":matched},report


def trace_summary(root):
    # Retained API for existing exact positive/negative parser tests.
    evidence,_=trace_diagnostics(root)
    return evidence


def trace_probe(root):
    detail={"tool_available":stock(TOOLS["strace"]),"state":"unavailable",
            "child_followed":False,"local_socket_observed":False}
    if not detail["tool_available"] or not stock(TOOLS["python3"]):
        return detail
    # This is a calibration, not a natural Python networking trace. Use an
    # explicit one-pair/one-byte libc control rather than socket.socketpair's
    # incidental Python metadata calls. Keep the parser strictly fail closed.
    child=("import ctypes as c,os,socket;"
           "lib=c.CDLL(None,use_errno=True);pair=(c.c_int*2)();"
           "lib.socketpair.argtypes=(c.c_int,c.c_int,c.c_int,c.POINTER(c.c_int));"
           "lib.socketpair.restype=c.c_int;"
           "assert lib.socketpair(socket.AF_UNIX,socket.SOCK_STREAM|socket.SOCK_CLOEXEC,0,pair)==0;"
           "lib.sendto.argtypes=(c.c_int,c.c_void_p,c.c_size_t,c.c_int,c.c_void_p,c.c_uint);"
           "lib.recvfrom.argtypes=(c.c_int,c.c_void_p,c.c_size_t,c.c_int,c.c_void_p,c.c_void_p);"
           "lib.sendto.restype=c.c_ssize_t;lib.recvfrom.restype=c.c_ssize_t;"
           "out=c.create_string_buffer(b'x');incoming=c.create_string_buffer(1);"
           "assert lib.sendto(pair[0],out,1,0,None,0)==1;"
           "assert lib.recvfrom(pair[1],incoming,1,0,None,None)==1 and incoming.raw==b'x';"
           "os.close(pair[0]);os.close(pair[1])")
    parent="import subprocess,sys; subprocess.run([sys.executable,'-I','-c',"+repr(child)+"],check=True)"
    # strace v6.8 print_array_ex also limits FD array elements by -s.
    # Two is the minimum for this fixed pair; a one-byte canary is exact.
    state,_=run([TOOLS["strace"],"-ff","--kill-on-exit","-s","2",
                 "-e","trace=clone,clone3,fork,vfork,execve,execveat,wait4,waitid,exit,exit_group,%network","-o",root/"call",
                 TOOLS["python3"],"-I","-c",parent],root)
    detail["state"]=state
    if state!="ok":
        return detail
    evidence,diagnostics=trace_diagnostics(root)
    detail["diagnostics"]=diagnostics
    if evidence is None:
        detail["state"]="inconclusive";return detail
    detail.update(evidence)
    detail["state"]="observed" if all(evidence.values()) else "inconclusive"
    return detail


def self_restriction_probe(root):
    """Bounded synthetic child only. Not real harness or recipient isolation."""
    detail={"state":"unavailable","abi":None,"qualifies_recipient":False}
    if not stock(TOOLS["cc"]):return detail
    source=Path(__file__).resolve().with_name("host_capability_self_restriction.c")
    if not source.is_file() or source.is_symlink() or source.stat().st_size>16384:
        detail["state"]="source-unavailable";return detail
    reviewed=root/"control.c";reviewed.write_bytes(source.read_bytes())
    binary=root/"control"
    state,_=run([TOOLS["cc"],"-Wall","-Wextra","-Werror","-O2",reviewed,"-o",binary],root,timeout=10)
    if state!="ok" or not binary.is_file() or binary.is_symlink():
        detail["state"]="compile-held";return detail
    private=root/"private";private.mkdir(mode=0o700)
    state,output=run([binary],private,timeout=5)
    match=re.fullmatch(rb"abi=([1-9][0-9]{0,3})\n(complete\n)?",output)
    if match and 3<=int(match.group(1))<=1000:detail["abi"]=int(match.group(1))
    if state=="ok" and match and match.group(2) and detail["abi"] is not None:
        detail["state"]="synthetic-controls-observed"
    else:detail["state"]="held"
    return detail


def protected_broker_probe(root,restriction):
    """Fixed synthetic recipient only, never an ordinary owner grant."""
    detail={"state":"unavailable","qualifies_recipient":False,"durable_grant_revocation":False}
    if restriction.get("state")!="synthetic-controls-observed" or not stock(TOOLS["cc"]):
        return detail
    source=Path(__file__).resolve().with_name("host_capability_protected_broker.c")
    if not source.is_file() or source.is_symlink() or source.stat().st_size>16384:
        detail["state"]="source-unavailable";return detail
    reviewed=root/"control.c";reviewed.write_bytes(source.read_bytes())
    binary=root/"control"
    state,_=run([TOOLS["cc"],"-Wall","-Wextra","-Werror","-O2",reviewed,"-o",binary],root,timeout=10)
    if state!="ok" or not binary.is_file() or binary.is_symlink():
        detail["state"]="compile-held";return detail
    private=root/"private";private.mkdir(mode=0o700)
    state,output=run([binary],private,timeout=13)
    # The exact child exit and own cleanup precede the fixed completion
    # bytes. No real grant, process identity, key, path, or message emitted.
    if state=="ok" and output==b"synthetic-protected-broker-complete\n" and not any(private.iterdir()):
        detail["state"]="synthetic-broker-observed"
    else:detail["state"]="held"
    return detail


def main():
    if not is_trial(os.environ):
        raise SystemExit("Hosted capability trial refused outside designated preview.")
    temp=Path(os.environ.get("RUNNER_TEMP",""))
    if (os.geteuid()==0 or not temp.is_absolute() or temp.resolve(strict=True)!=temp
            or not temp.is_dir() or temp.stat().st_uid!=os.geteuid()):
        raise SystemExit("Hosted capability trial requires an owned disposable runner directory.")
    with TemporaryDirectory(prefix="pb-capability-",dir=temp) as folder:
        root=Path(folder)
        namespace=root/"namespace";namespace.mkdir(mode=0o700)
        trace=root/"trace";trace.mkdir(mode=0o700)
        restriction=root/"restriction";restriction.mkdir(mode=0o700)
        broker=root/"broker";broker.mkdir(mode=0o700)
        self_result=self_restriction_probe(restriction)
        broker_result=protected_broker_probe(broker,self_result)
        grant_result={"state":"unavailable","durable_grant_revocation":False,"qualifies_recipient":False}
        if broker_result.get("state")=="synthetic-broker-observed":
            if __package__: from .host_capability_grant_calibration import calibrate
            else: from host_capability_grant_calibration import calibrate
            grant_root=root/"grant-calibration";grant_root.mkdir(mode=0o700)
            grant_result=calibrate(broker/"control",grant_root)
        result={"kind":"hosted-capability-observation","qualifies_product":False,
                "delegated_trace_established":False,
                "namespace":namespace_probe(namespace),"trace":trace_probe(trace),
                "self_restriction":self_result,"protected_broker":broker_result,
                "protected_grant_calibration":grant_result}
    print("Native CI capability: "+json.dumps(result,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
