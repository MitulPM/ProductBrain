"""Additive stock guest preflight contract; no production authority or Codex launch.

Only a signed guest controller may provision this diagnostic's distinct root,
attach the same-job receipt and launch the exact stock argv. This module has
no host launcher. It intentionally cannot admit a protected recipient or
change the existing root/service/supervisor enablement flags.
"""
import json
import os
from pathlib import Path
import socket
import stat
import sys

if __package__:
    from . import protected_recipient_service as service, protected_recipient_root as root
else:
    # -I removes script directory. Never add any path before fixed stock
    # child identity and canonical installed location have been verified.
    if os.getuid()!=65533 or os.geteuid()!=65533 or Path(__file__).resolve()!=Path('/opt/productbrain/stock_preflight.py'):
        raise SystemExit(3)
    sys.path.insert(0,'/opt/productbrain')
    import protected_recipient_service as service
    import protected_recipient_root as root

BASE=Path('/opt/pb-protected-stock-preflight')
UNIT='pb-protected-stock-preflight.service'
BROKER=Path('/run/pb-protected-stock-preflight/broker.sock')
PRIVATE=Path('/run/pb-protected-stock-preflight/private')
CHILD=Path('/opt/productbrain/stock_preflight.py')
ADMISSION=Path('/opt/productbrain/stock_admission.json')
FIELDS={'candidate','tree','run','attempt','startup_sha256','binary_sha256','controller_pid'}
PATHS=('selected-db','excluded-db','owner-key')
require=service.require


def argv():
    """Same stock properties, separate fixed root/socket/unit, Python probe only."""
    previous=service.fixed_launch_argv()
    result=[part.replace(str(service.BASE),str(BASE)).replace(str(service.BROKER),str(BROKER)).replace(service.UNIT,UNIT) for part in previous]
    require(result[-4:]==['--','/usr/bin/python3','-I',str(service.WRAPPER)])
    result[-1]=str(CHILD)
    return result


def admission(raw, startup):
    """Exact same-job pinned startup receipt, not proof that child ran."""
    row=root.decode(raw,4096)
    require(type(row) is dict and set(row)==FIELDS and type(row['controller_pid']) is int and row['controller_pid']>1)
    receipt=root.startup_record(startup,row['startup_sha256'])
    require(all(row[k]==receipt[k] for k in ('candidate','tree','run','attempt','binary_sha256')))
    return row


def child_probe():
    """Fixed isolated child; no arbitrary argv, files, socket or host service.

    The controller must independently pin the sentinels, stock service
    invocation/cgroup, namespaces, mounts, and normal termination. Child-only
    results deliberately never claim any of those proofs.
    """
    require(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==service.UID
            and set(os.getgroups())<={service.UID})
    require(Path(__file__).resolve()==CHILD and not sys.argv[1:])
    # Both immutable files are fixed paths; no recovery or fallback.
    raw=root.read_exact(ADMISSION,4096,0)
    startup=root.read_exact(CHILD.parent/'startup.json',2048,0)
    row=admission(raw,startup)
    for file in (ADMISSION,CHILD.parent/'startup.json'):
        require(stat.S_IMODE(file.lstat().st_mode)==0o444)
    for name in PATHS:
        service.negative_file(str(PRIVATE/name))
        service.negative_file('/proc/'+str(row['controller_pid'])+'/root'+str(PRIVATE/name))
    service.negative_unix('/run/dbus/system_bus_socket')
    service.negative_unix('/run/pb-protected-stock-preflight/foreign.sock')
    service.negative_ip(socket.AF_INET);service.negative_ip(socket.AF_INET6)
    # No inherited FD filtering: anything other than the stock 0/1/2 holds.
    for name in os.listdir('/proc/self/fd'):
        require(name.isdigit())
        if int(name)>2:require(not os.path.lexists('/proc/self/fd/'+name))
    require(all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (0,1)))
    return {'state':'stock_preflight_child_observed','startup_sha256':row['startup_sha256'],
            'protected_files_denied':True,'foreign_ipc_denied':True,'direct_ip_denied':True,
            'unexpected_fd_absent':True,'qualifies_recipient':False,'qualifies_product':False}


if __name__=='__main__':
    # Only installed immutable child path and fixed UID can reach this probe.
    try: print(json.dumps(child_probe(),sort_keys=True,separators=(',',':')),flush=True)
    except Exception: raise SystemExit(3) from None
