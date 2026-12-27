"""Disabled synthetic authority cut; no ordinary issuance, launch or transport.

Requires a trusted caller's independently proven protected recipient identity.
Credentials identify the sending process, not its confinement or descendants.
Uses existing GrantStore only, no duplicate persistent authority model.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import select
import socket
import sqlite3
import struct
import threading
import time
from engine.python.grant_store import GrantStore, Denied

CREDS=struct.Struct('3i')
MAX_REQUEST=4096
MAX_REPLY=16384
FIELDS=('bytes','reference')


def require(ok):
    if not ok:raise Denied()


def boot_seconds():
    try:return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1_000_000_000
    except (OSError,AttributeError):raise Denied() from None


def identity(pid):
    raw=(Path('/proc')/str(pid)/'stat').read_text();fields=raw[raw.rfind(')')+2:].split()
    require(fields[0] not in ('Z','X'));start=int(fields[19]);exe=(Path('/proc')/str(pid)/'exe').stat()
    return start,exe.st_dev,exe.st_ino


@dataclass(frozen=True)
class ExpectedPeer:
    pid:int
    uid:int
    gid:int
    identity:tuple


class Peer:
    def __init__(self,sock,expected):
        self.sock=sock;self.expected=expected;self.pidfd=None
        require(type(expected) is ExpectedPeer and expected.pid>0 and sock.family==socket.AF_UNIX and
                sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET)
        try:
            self.pidfd=os.pidfd_open(expected.pid)
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            sock.setblocking(False);self.check()
        except Exception:
            self.close();raise
    def close(self):
        if self.pidfd is not None:os.close(self.pidfd);self.pidfd=None
    def check(self):
        try:
            expected=self.expected;require(self.pidfd is not None and not select.select([self.pidfd],[],[],0)[0])
            require(CREDS.unpack(self.sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CREDS.size))==(expected.pid,expected.uid,expected.gid))
            require(identity(expected.pid)==expected.identity)
        except (OSError,ValueError,IndexError,struct.error):raise Denied() from None
    def receive(self):
        self.check()
        try:
            raw,anc,flags,_=self.sock.recvmsg(MAX_REQUEST+1,socket.CMSG_SPACE(CREDS.size)+socket.CMSG_SPACE(16),socket.MSG_CMSG_CLOEXEC)
        except (OSError,AttributeError):raise Denied() from None
        # Any undesired SCM_RIGHTS are closed, even on a truncated/invalid frame.
        for level,kind,data in anc:
            if (level,kind)==(socket.SOL_SOCKET,socket.SCM_RIGHTS):
                for (fd,) in struct.iter_unpack('i',data[:len(data)//4*4]):os.close(fd)
        require(0<len(raw)<=MAX_REQUEST and not flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) and len(anc)==1)
        level,kind,data=anc[0];require((level,kind)==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS) and len(data)==CREDS.size)
        e=self.expected;require(CREDS.unpack(data)==(e.pid,e.uid,e.gid));self.check()
        def unique(pairs):
            out={}
            for key,value in pairs:require(key not in out);out[key]=value
            return out
        try:return json.loads(raw,object_pairs_hook=unique)
        except (ValueError,UnicodeError,RecursionError):raise Denied() from None
    def release(self,raw):
        self.check();require(type(raw) is bytes and 0<len(raw)<=MAX_REPLY)
        try:require(self.sock.send(raw)==len(raw))
        except OSError:raise Denied() from None


class SyntheticAuthority:
    """One owner, one exact synthetic grant; token stays server-side only.

    The caller must establish recipient isolation independently. This module
    does not make a peer protected, expose an owner API, or write product data.
    """
    def __init__(self,db,incarnation,principal,product,reference,peer,*,now=boot_seconds):
        self.db=db;self.peer=peer;self.lock=threading.RLock();self.key=object()
        self.store=GrantStore(db,incarnation,self.key,now=now)
        self.principal=principal;self.product=product;self.reference=reference;self.grant=None
    def issue_synthetic(self,ttl=30):
        with self.lock:
            require(self.grant is None);self.peer.check()
            self.grant=self.store.issue(self.key,self.principal,self.product,self.reference,FIELDS,ttl)
            # No token return to the recipient. Owner-side tests only.
            return self.grant['id']
    def revoke(self):
        with self.lock:
            require(self.grant is not None);self.store.revoke(self.key,self.grant['id'])
    def prepare(self,request):
        with self.lock:
            self.peer.check();require(self.grant is not None and type(request) is dict and
                    set(request)=={'operation','product','reference','fields'} and request['operation']=='read_evidence' and
                    request['product']==self.product and request['reference']==self.reference and request['fields']==list(FIELDS))
            return self.store.authorize(self.grant['token'],self.principal,self.product,'read_evidence',self.reference,FIELDS)
    def bound(self,lease):
        require(self.grant is not None and lease.grant_id==self.grant['id'] and
                (lease.principal,lease.product,lease.reference,lease.fields)==(self.principal,self.product,self.reference,FIELDS))
        self.store.require_current(lease)

    def fetch(self,lease,fetcher):
        # A queued revoke prevents fetch. In-flight revoke cannot erase an
        # effect already read; delivery rechecks and denies it afterward.
        with self.lock:
            try:
                self.db.execute('BEGIN IMMEDIATE')
                try:
                    self.peer.check();self.bound(lease)
                    return fetcher(lease.product,lease.reference)
                finally:self.db.rollback()
            except sqlite3.Error:raise Denied() from None
    def deliver(self,lease,result):
        # Owner serialization plus SQLite write reservation: another owner
        # API revoke cannot commit between final lease check and one atomic
        # nonblocking seqpacket send. No retry (including EAGAIN).
        with self.lock:
            try:
                self.db.execute('BEGIN IMMEDIATE')
                try:
                    self.peer.check();self.bound(lease);projection=self.store.deliver(lease,result)
                    require(set(projection)==set(FIELDS) and type(projection['bytes']) is str and
                            projection['reference']==self.reference)
                    raw=json.dumps({'state':'passage','passage':projection},sort_keys=True,separators=(',',':')).encode('utf-8')
                    self.bound(lease);self.peer.release(raw)
                finally:
                    # Read-only transaction; no durability claim from release.
                    self.db.rollback()
            except (sqlite3.Error,ValueError,TypeError,UnicodeError):raise Denied() from None
    def once(self,fetcher):
        try:
            lease=self.prepare(self.peer.receive());result=self.fetch(lease,fetcher);self.deliver(lease,result)
            return True
        except Denied:return False
