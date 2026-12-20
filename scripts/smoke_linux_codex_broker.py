"""Disposable actual Codex app-server broker feasibility; never exposes workspace data."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import tempfile
from threading import Event, Thread

from smoke_linux_codex import codex, host_read, selected_tools, start_thread, TOOL

REFERENCE="a"*32+"#text"
OTHER="b"*32+"#text"
QUOTE="This is a fixed disposable managed-child probe."


def proc(pid):
    """Kernel stat: parent id and monotonic process start tick, not argv or supplied IDs."""
    name=Path(f"/proc/{pid}/stat").read_text()
    fields=name[name.rindex(")")+2:].split()
    return int(fields[1]),int(fields[19])


def from_owner(peer,pinned):
    """Conservative live ancestry; pidfd and stable snapshots, not a project boundary."""
    expected,start,pidfd=pinned
    try:
        if bool(select.select([pidfd],[],[],0)[0]) or proc(expected)[1]!=start:
            return False
        found=[]
        while peer>1 and peer not in {pid for pid,_ in found} and len(found)<16:
            parent,stamp=proc(peer)
            found.append((peer,(parent,stamp)))
            if parent==expected:
                return (not bool(select.select([pidfd],[],[],0)[0])
                        and proc(expected)[1]==start and all(proc(pid)==info for pid,info in found))
            peer=parent
    except (OSError,ValueError,IndexError):
        return False
    return False


@contextmanager
def broker(path, resolve=None):
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    listener.bind(str(path))
    os.chmod(path,0o600)
    listener.listen(8)
    listener.settimeout(.2)
    stop=Event()
    results=[]
    pinned=[]

    def pin(pid):
        assert not pinned
        fd=os.pidfd_open(pid)
        try:
            pinned.append((pid,proc(pid)[1],fd))
        except BaseException:
            os.close(fd)
            raise

    def run():
        while not stop.is_set():
            try:
                conn,_=listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                try:
                    creds=conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i"))
                    pid,uid,_=struct.unpack("3i",creds)
                    with conn.makefile("rb") as stream:
                        line=stream.readline(256)
                    request=json.loads(line)
                    matched=(uid==os.getuid() and bool(pinned) and from_owner(pid,pinned[0]))
                    result={}
                    if matched and isinstance(request,dict) and set(request)=={"reference"}:
                        reference=request["reference"]
                        if resolve is not None:
                            result=resolve(reference)
                        elif reference==REFERENCE:
                            result={"reference":REFERENCE,"quote":QUOTE}
                    results.append(("managed" if matched else "denied",bool(result)))
                    conn.sendall(json.dumps(result).encode("ascii")+b"\n")
                except (OSError,ValueError):
                    continue

    thread=Thread(target=run,daemon=True)
    thread.start()
    try:
        yield pin,results
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=3)
        if pinned:
            os.close(pinned[0][2])


def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true","Only a disposable CI runner qualifies this host."
    executable=Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="pb-broker-",dir="/tmp") as temp:
        root=Path(temp)
        project,profile=root/"selected",root/"profile"
        project.mkdir(mode=0o700);profile.mkdir(mode=0o700)
        subprocess.run(["git","init","-q",str(project)],check=True)
        worker=Path(__file__).with_name("smoke_linux_codex_broker_worker.py").resolve()
        addr=root/"broker.sock"
        settings=(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
                  '[mcp_servers.productbrain]\n'
                  f'command = {json.dumps(sys.executable)}\n'
                  f'args = {json.dumps([str(worker),str(addr)])}\n'
                  f'cwd = {json.dumps(str(project))}\n'
                  'startup_timeout_sec = 8\ntool_timeout_sec = 10\n')
        (profile/"config.toml").write_text(settings)
        with broker(addr) as (pin,records), codex(executable,profile,project,on_start=pin) as (request,version):
            thread=start_thread(request,project)
            assert TOOL in selected_tools(request,thread)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as unbound:
                unbound.settimeout(2)
                unbound.connect(str(addr))
                unbound.sendall(json.dumps({"reference":REFERENCE}).encode("ascii")+b"\n")
                with unbound.makefile("rb") as stream:
                    assert json.loads(stream.readline(256))=={}
            allowed=host_read(request,thread,REFERENCE)
            assert allowed.get("structuredContent")=={"reference":REFERENCE,"quote":QUOTE},records
            denied=host_read(request,thread,OTHER)
            assert denied.get("isError") is True,denied
            assert records==[("denied",False),("managed",True),("managed",False)],records
            print(f"Actual offline Codex managed child {version}: exact probe allowed; unrelated process and other ref denied; no real workspace or model.",flush=True)


if __name__=="__main__":
    main()
