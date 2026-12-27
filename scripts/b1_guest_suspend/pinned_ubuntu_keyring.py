"""Exact Ubuntu Noble package keyring bytes, not trust in mutable mode bits.

The pins were obtained from the official ubuntu-keyring 2023.11.28.1
package, authenticated by its published SHA256 before reading the regular
root-owned archive members. A different installed version is held; there
is no network fallback or chmod of an actual stock file.
"""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import tempfile

PACKAGE_SHA256='36de43b15853ccae0028e9a767613770c704833f82586f28eb262f0311adb8a8'
PINS={
    'cloud':(Path('/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg'),2444,
             'c2d40d925557dbe9a0745c12ca0dc98bed593ce9a6652f1b2faa1ff0858dbf2f'),
    'archive':(Path('/usr/share/keyrings/ubuntu-archive-keyring.gpg'),3607,
               '80a36b0a6de2f69f49d2df75ef473ccde121e9e190b9ea01d20a4f63778d5c31'),
}


class KeyringHeld(ValueError):pass


def require(ok):
    if not ok:raise KeyringHeld('pinned stock keyring held')


def identity(info):
    return (info.st_dev,info.st_ino,info.st_uid,info.st_gid,info.st_mode,info.st_nlink,
            info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def verified_bytes(path,size,sha,owner):
    # O_NONBLOCK avoids a FIFO replacement hanging before descriptor check.
    # Exact bytes, not the installed pathname or group permissions, are the
    # trust anchor; still require a stable, root-owned single regular inode.
    path=Path(path)
    before=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISREG(before.st_mode) and
            before.st_uid==owner and before.st_nlink==1 and before.st_size==size)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as stream:
        require(identity(os.fstat(stream.fileno()))==identity(before))
        raw=stream.read(size+1)
        require(identity(os.fstat(stream.fileno()))==identity(before))
    require(identity(path.lstat())==identity(before) and path.resolve(strict=True)==path)
    require(len(raw)==size and hashlib.sha256(raw).hexdigest()==sha)
    return raw


@contextmanager
def snapshot(root,kind):
    require(kind in PINS)
    source,size,sha=PINS[kind]
    raw=verified_bytes(source,size,sha,0)
    root=Path(root)
    info=root.lstat()
    require(root.resolve(strict=True)==root and stat.S_ISDIR(info.st_mode) and
            info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700)
    with tempfile.TemporaryDirectory(prefix='pb-keyring-',dir=root) as directory:
        path=Path(directory)/'trusted.gpg'
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o400)
        with os.fdopen(fd,'wb') as stream:stream.write(raw)
        before=path.lstat()
        require(stat.S_IMODE(before.st_mode)==0o400 and verified_bytes(path,size,sha,os.geteuid())==raw)
        yield path
        require(identity(path.lstat())==identity(before) and verified_bytes(path,size,sha,os.geteuid())==raw)
