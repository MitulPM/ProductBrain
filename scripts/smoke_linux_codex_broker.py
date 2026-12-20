"""Disposable actual Codex app-server broker feasibility; never exposes workspace data."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import socket
import struct
from threading import Event, Thread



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
def broker(path, resolve):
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
                        result=resolve(reference)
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
