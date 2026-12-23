"""Kernel peer check for one disposable, test-only local proposal broker."""
from contextlib import contextmanager
import json
import os
import socket
import struct
from threading import Event, Thread

from smoke_linux_codex_broker import from_owner, proc
from smoke_linux_codex_proposal_worker import LIMIT, object_pairs, valid


@contextmanager
def proposal_broker(path, stage):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        os.chmod(path,0o600)
        listener.listen(4)
        listener.settimeout(.2)
        stop=Event()
        peers=[]
        errors=[]

        def pin(pid):
            if peers:
                raise ValueError("A test host is already bound.")
            stamp=proc(pid)[1]
            peers.append((pid,stamp,os.pidfd_open(pid)))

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
                        raw=conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i"))
                        pid,uid,_=struct.unpack("3i",raw)
                        allowed=uid==os.getuid() and len(peers)==1 and from_owner(pid,peers[0])
                        result=False
                        if allowed:
                            with conn.makefile("rb") as stream:
                                line=stream.readline(LIMIT+1)
                            if len(line)<=LIMIT and line.endswith(b"\n"):
                                value=json.loads(line,object_pairs_hook=object_pairs)
                                result=valid(value) and stage(value)
                        conn.sendall(b'{"state":"staged"}\n' if result else b'{"state":"unavailable"}\n')
                    except (TimeoutError,OSError,ValueError,RecursionError):
                        continue
                    except Exception as exc:
                        errors.append(type(exc).__name__)
                        return

        thread=Thread(target=run,daemon=True)
        thread.start()
        try:
            yield pin
            if errors:
                raise RuntimeError("Disposable proposal broker failed: "+errors[0])
        finally:
            stop.set()
            listener.close()
            thread.join(timeout=3)
            if peers:
                os.close(peers[0][2])
