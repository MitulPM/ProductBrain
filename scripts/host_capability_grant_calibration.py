"""Capability-only extension: real GrantStore behind the fixed protected child.

No ordinary owner, product, agent/host, provider or credentials. The caller
must supply the exact already-reviewed compiled synthetic C control.
"""
import os
import secrets
import socket
import sqlite3
import struct
import subprocess
import select
import time
from pathlib import Path
from contextlib import closing
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.python.grant_store import GrantStore,Denied

REFERENCE="synthetic-selected#text"
PRODUCT="synthetic-product"
FIELDS=("reference","bytes")
PASSAGE=b"synthetic approved passage\n"


def _start(pid):
    raw=(Path("/proc")/str(pid)/"stat").read_text()
    fields=raw[raw.rfind(")")+2:].split()
    if fields[0] in ("Z","X"):raise ValueError("dead child")
    return int(fields[19])


def calibrate(binary,root):
    """Return only fixed bounded booleans, never grant IDs, tokens or paths."""
    result={"state":"held","phase":"workspace","durable_grant_revocation":False,"qualifies_recipient":False}
    if os.geteuid()==0 or root.is_symlink() or not root.is_dir() or root.stat().st_uid!=os.geteuid() or root.stat().st_mode&0o777!=0o700 or any(root.iterdir()):
        return result
    for name,raw in (("selected-db",PASSAGE),("excluded-db",b"synthetic denied input\n"),("owner-key",b"synthetic denied key\n")):
        with os.fdopen(os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as f:f.write(raw)
        if (root/name).read_bytes()!=raw:return result
    journal=root/"grant-journal.sqlite3"
    with os.fdopen(os.open(journal,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):pass
    owner=object();incarnation="synthetic-calibration";nonce=secrets.token_bytes(16)
    db=None;process=None;pidfd=None
    # Explicit channel lifetime, not a new network listener.
    try:
        result["phase"]="protected_child"
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with parent,child:
            parent.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1);parent.settimeout(3)
            process=subprocess.Popen([str(binary),"--grant-calibration",str(child.fileno())],
                pass_fds=(child.fileno(),),cwd=root,env={"PATH":"/usr/bin:/bin","HOME":str(root)},
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            child.close();pidfd=os.pidfd_open(process.pid);start=_start(process.pid)
            principal="synthetic-pinned-"+str(process.pid)+"-"+str(start)
            def live():
                try:return process.poll() is None and not select.select([pidfd],[],[],0)[0] and _start(process.pid)==start
                except (OSError,ValueError,IndexError):return False
            def receive(step):
                data,anc,flags,_=parent.recvmsg(17,socket.CMSG_SPACE(struct.calcsize("3i")))
                if flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or len(data)!=17 or len(anc)!=1 or not live():
                    raise ValueError("invalid frame")
                level,kind,creds=anc[0]
                if (level,kind)!=(socket.SOL_SOCKET,socket.SCM_CREDENTIALS) or struct.unpack("3i",creds)!=(process.pid,os.getuid(),os.getgid()) or data[16]!=step:
                    raise ValueError("wrong peer")
                return data[:16]
            db=sqlite3.connect(journal,isolation_level=None)
            clock=lambda:int(time.monotonic())
            grants=GrantStore(db,incarnation,owner,now=clock)
            def issue(ttl=30):return grants.issue(owner,principal,PRODUCT,REFERENCE,FIELDS,ttl)
            def lease(grant,**override):
                if not live():raise Denied()
                args=dict(token=grant["token"],principal=principal,product=PRODUCT,operation="read_evidence",reference=REFERENCE,fields=FIELDS)
                args.update(override);return grants.authorize(**args)
            fetches=0
            def fetch(valid):
                nonlocal fetches
                grants.require_current(valid)
                if valid.reference!=REFERENCE or valid.product!=PRODUCT:raise Denied()
                fetches+=1
                return {"reference":REFERENCE,"bytes":(root/"selected-db").read_bytes(),"caption":"synthetic hidden caption"}
            def denied(fn):
                before=fetches
                try:fn()
                except Denied:
                    if fetches!=before:raise ValueError("denied access fetched")
                    return
                raise ValueError("denial accepted")
            initial,queued,inflight,unrelated=(issue() for _ in range(4))
            parent.sendall(nonce)
            if receive(0)==nonce:raise ValueError("wrong nonce accepted")
            parent.sendall(b"N")
            result["phase"]="wrong_scope"
            for change in ({"principal":"other"},{"product":"foreign"},{"reference":"foreign#text"},{"fields":("caption",)},{"operation":"write"}):
                denied(lambda:lease(initial,**change))
            result["phase"]="selected_read"
            if receive(1)!=nonce:raise ValueError("wrong nonce")
            valid=lease(initial);read=grants.deliver(valid,fetch(valid))
            if read!={"reference":REFERENCE,"bytes":PASSAGE}:raise ValueError("projection differs")
            parent.sendall(read["bytes"])
            result["phase"]="queued_revoke"
            if receive(2)!=nonce:raise ValueError("wrong nonce")
            prepared=lease(queued);grants.revoke(owner,queued["id"])
            db.close();db=sqlite3.connect(journal,isolation_level=None);grants=GrantStore(db,incarnation,owner,now=clock)
            denied(lambda:fetch(prepared));denied(lambda:lease(queued));parent.sendall(b"N")
            result["phase"]="inflight_revoke"
            if receive(3)!=nonce:raise ValueError("wrong nonce")
            valid=lease(inflight);pending=fetch(valid);grants.revoke(owner,inflight["id"])
            denied(lambda:grants.deliver(valid,pending));parent.sendall(b"N")
            result["phase"]="expiry"
            if receive(4)!=nonce:raise ValueError("wrong nonce")
            expiring=issue(1);deadline=time.monotonic()+2
            while clock()<expiring["expires"]:
                if time.monotonic()>=deadline:raise ValueError("expiry unavailable")
                time.sleep(.01)
            denied(lambda:lease(expiring));parent.sendall(b"N")
            result["phase"]="unrelated_and_dead"
            if receive(5)!=nonce:raise ValueError("wrong nonce")
            valid=lease(unrelated);read=grants.deliver(valid,fetch(valid))
            if read!={"reference":REFERENCE,"bytes":PASSAGE}:raise ValueError("unrelated result differs")
            parent.sendall(read["bytes"])
            if process.wait(timeout=3)!=0 or live():raise ValueError("child cleanup failed")
            denied(lambda:lease(unrelated))
            if fetches!=3:raise ValueError("fetch count differs")
            result["phase"]="durable_reopen"
            # Durable generation and no bearer storage; re-open again.
            db.close();db=sqlite3.connect(journal,isolation_level=None)
            for revoked in (queued,inflight):
                if db.execute("SELECT generation,revoked FROM local_grants WHERE grant_id=?",(revoked["id"],)).fetchone()!=(2,1):
                    raise ValueError("revocation not durable")
            dump=" ".join(db.iterdump())
            if any(item["token"] in dump for item in (initial,queued,inflight,unrelated,expiring)):
                raise ValueError("bearer retained")
            result={"state":"synthetic-grant-calibration-observed","durable_grant_revocation":True,"qualifies_recipient":False,
                    "queued_no_fetch":True,"inflight_reply_denied":True,"expired_no_fetch":True,"dead_peer_denied":True,
                    "wrong_scope_denied":True,"unrelated_grant_preserved":True}
    except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError,struct.error,TypeError):
        if process is not None and process.poll() is not None:result["child_exit"]=process.returncode
    finally:
        if db is not None:db.close()
        if pidfd is not None:os.close(pidfd)
        if process is not None and process.poll() is None:process.kill();process.wait(timeout=3)
    return result
