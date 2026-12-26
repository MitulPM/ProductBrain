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
TOOLS = {name:Path("/usr/bin") / name for name in ("bwrap", "strace", "dash", "readlink", "ldd", "python3")}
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


def trace_summary(root):
    files=sorted(root.glob("call.*"))
    if len(files)!=2:
        return None
    traces={}
    for item in files:
        if not re.fullmatch(r"call\.[0-9]+",item.name) or item.is_symlink() or not item.is_file():
            return None
        if not 0<item.stat().st_size<=MAX_OUTPUT:
            return None
        rows=item.read_text(encoding="ascii",errors="strict").splitlines()
        if not rows or rows[-1]!="+++ exited with 0 +++" or any(
                "<unfinished ...>" in row or "resumed>" in row or "strace:" in row
                or "killed by" in row for row in rows):
            return None
        traces[int(item.suffix[1:])]=rows
    # Exactly two processes and an actual creation result identifying the
    # second trace. Restrict the synthetic network calls to this child's
    # private AF_UNIX socketpair and matching send/receive descriptors.
    spawns=[(pid,int(m.group(1))) for pid,rows in traces.items() for row in rows
            if (m:=re.match(r"(?:clone3?|fork|vfork)\(.* = ([1-9][0-9]*)$",row))]
    if len(spawns)!=1 or set(spawns[0])!=set(traces):
        return None
    parent,child=spawns[0]
    recognized_process=re.compile(r"(?:execve|execveat|clone3?|fork|vfork|wait4|waitid|exit|exit_group)\(")
    pairs=[];sends=[];receives=[]
    for pid,rows in traces.items():
        if sum(bool(re.match(r"execve\(",r) and r.endswith(" = 0")) for r in rows)!=1:
            return None
        for row in rows:
            if recognized_process.match(row) or row.startswith(("--- SIGCHLD ","+++ exited with 0 +++")):
                continue
            if pid!=child:
                return None
            if m:=re.fullmatch(r"socketpair\(AF_UNIX,.*\[([0-9]+), ([0-9]+)\]\) = 0",row):
                pairs.append(tuple(map(int,m.groups())))
            elif m:=re.match(r"sendto\(([0-9]+),.* = 1$",row):
                sends.append(int(m.group(1)))
            elif m:=re.match(r"recvfrom\(([0-9]+),.* = 1$",row):
                receives.append(int(m.group(1)))
            else:
                return None
    return {"child_followed":True,
            "local_socket_observed":len(pairs)==1 and sends==[pairs[0][0]] and receives==[pairs[0][1]]}


def trace_probe(root):
    detail={"tool_available":stock(TOOLS["strace"]),"state":"unavailable",
            "child_followed":False,"local_socket_observed":False}
    if not detail["tool_available"] or not stock(TOOLS["python3"]):
        return detail
    child="import socket; a,b=socket.socketpair(); a.send(b'x'); assert b.recv(1)==b'x'; a.close(); b.close()"
    parent="import subprocess,sys; subprocess.run([sys.executable,'-I','-c',"+repr(child)+"],check=True)"
    state,_=run([TOOLS["strace"],"-ff","--kill-on-exit","-s","0",
                 "-e","trace=clone,clone3,fork,vfork,execve,execveat,wait4,waitid,exit,exit_group,%network","-o",root/"call",
                 TOOLS["python3"],"-I","-c",parent],root)
    detail["state"]=state
    if state!="ok":
        return detail
    evidence=trace_summary(root)
    if evidence is None:
        detail["state"]="inconclusive";return detail
    detail.update(evidence)
    detail["state"]="observed" if all(evidence.values()) else "inconclusive"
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
        result={"kind":"hosted-capability-observation","qualifies_product":False,
                "delegated_trace_established":False,
                "namespace":namespace_probe(namespace),"trace":trace_probe(trace)}
    print("Native CI capability: "+json.dumps(result,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
