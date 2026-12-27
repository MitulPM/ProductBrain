"""Opt-in prerequisite for local-only metadata checks; unused by Discovery.

No grant, content read, filesystem enumeration, timer, or fallback. The
filesystem type check does not attest to a block device's physical backing.
Linux x86-64 only; unknown kernels, mounts and types are refused.
"""
from contextlib import contextmanager
import ctypes
import os
import platform
import stat

if __package__:
    from .selected_files import _parts, _stamp
else:
    from selected_files import _parts, _stamp

# Linux UAPI constants (not a filesystem provenance claim).
# tmpfs is memory-backed. Listed native filesystems may have remote-backed
# block devices; this primitive alone cannot authorize background monitoring.
LOCAL_FS_TYPES = frozenset((0x01021994, 0xEF53, 0x58465342, 0x9123683E))
RESOLVE = 0x01 | 0x02 | 0x04 | 0x08  # NO_XDEV, NO_MAGICLINKS, NO_SYMLINKS, BENEATH
SYS_OPENAT2 = 437
MAX_ROOT_PARTS = 32


class MetadataUnavailable(ValueError):
    def __init__(self):
        super().__init__("Local metadata boundary is unavailable.")


class _OpenHow(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64), ("resolve", ctypes.c_uint64)]


class _StatFs(ctypes.Structure):
    # Linux x86-64 native struct statfs, 120 bytes.
    _fields_ = [
        ("f_type", ctypes.c_long), ("f_bsize", ctypes.c_long),
        ("f_blocks", ctypes.c_ulong), ("f_bfree", ctypes.c_ulong), ("f_bavail", ctypes.c_ulong),
        ("f_files", ctypes.c_ulong), ("f_ffree", ctypes.c_ulong), ("f_fsid", ctypes.c_int * 2),
        ("f_namelen", ctypes.c_long), ("f_frsize", ctypes.c_long), ("f_flags", ctypes.c_long),
        ("f_spare", ctypes.c_long * 4),
    ]


def _libc():
    if platform.system() != "Linux" or platform.machine() != "x86_64" or ctypes.sizeof(_StatFs) != 120:
        raise MetadataUnavailable()
    return ctypes.CDLL(None, use_errno=True)


def _filesystem(fd):
    libc = _libc()
    info = _StatFs()
    libc.fstatfs.argtypes = (ctypes.c_int, ctypes.POINTER(_StatFs))
    libc.fstatfs.restype = ctypes.c_int
    if libc.fstatfs(fd, ctypes.byref(info)) != 0:
        raise MetadataUnavailable()
    return info.f_type & 0xffffffff


@contextmanager
def _open_beneath(root, relative, *, directory=False):
    if (not isinstance(relative, str) or not relative or relative.startswith("/")
            or any(p in ("", ".", "..") or "\0" in p for p in relative.split("/"))):
        raise MetadataUnavailable()
    libc = _libc()
    how = _OpenHow(os.O_PATH | os.O_CLOEXEC | (os.O_DIRECTORY if directory else 0), 0, RESOLVE)
    libc.syscall.restype = ctypes.c_long
    # ENOSYS, EXDEV, ELOOP, EAGAIN, EINVAL and denied syscalls all fail closed.
    fd = libc.syscall(ctypes.c_long(SYS_OPENAT2), ctypes.c_int(root),
                      ctypes.c_char_p(os.fsencode(relative)), ctypes.byref(how),
                      ctypes.c_size_t(ctypes.sizeof(how)))
    if fd < 0:
        raise MetadataUnavailable()
    try:
        yield fd
    finally:
        os.close(fd)


def _identity(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def _valid_identity(value):
    return isinstance(value, tuple) and len(value) == 2 and all(type(x) is int and x >= 0 for x in value)


def _check_fs(fd, expected_type, expected_dev):
    if _filesystem(fd) != expected_type or _identity(fd)[0] != expected_dev:
        raise MetadataUnavailable()


def exact_metadata(owner_root, relative_leaf, expected_root, expected_parent):
    """Return a stat stamp for a previously owner-selected leaf only.

    Caller supplies *trusted stored* root and parent identity, not renderer
    values. Must separately recheck current grant and authority before and
    after this boundary. No assurance of filesystem backing, lifecycle, or
    durable owner consent is provided by this function.
    """
    if (not isinstance(owner_root, str) or not owner_root.startswith("/") or owner_root == "/"
            or len(owner_root) > 4096 or not _valid_identity(expected_root) or not _valid_identity(expected_parent)):
        raise MetadataUnavailable()
    root_parts = owner_root[1:].split("/")
    if len(root_parts) > MAX_ROOT_PARTS or any(p in ("", ".", "..") or "\0" in p for p in root_parts):
        raise MetadataUnavailable()
    try:
        parts = _parts(relative_leaf)
        if len(relative_leaf) > 512:
            raise MetadataUnavailable()
        # The only absolute open is the process's existing root. Do not open
        # selected path at all until this descriptor's filesystem is approved.
        _libc()
        system_root = os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            fs_type = _filesystem(system_root)
            device = _identity(system_root)[0]
            if fs_type not in LOCAL_FS_TYPES or expected_root[0] != device or expected_parent[0] != device:
                raise MetadataUnavailable()
            def observe():
                with _open_beneath(system_root, owner_root[1:], directory=True) as root:
                    _check_fs(root, fs_type, device)
                    if _identity(root) != expected_root:
                        raise MetadataUnavailable()
                    # Re-open exactly the selected parent (or use selected
                    # root), not a pathname supplied by the poll request.
                    def leaf(parent):
                        _check_fs(parent, fs_type, device)
                        if _identity(parent) != expected_parent:
                            raise MetadataUnavailable()
                        with _open_beneath(parent, parts[-1]) as fd:
                            _check_fs(fd, fs_type, device)
                            info = os.fstat(fd)
                            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                                raise MetadataUnavailable()
                            return _stamp(info)
                    if len(parts) == 1:
                        return leaf(root)
                    with _open_beneath(root, "/".join(parts[:-1]), directory=True) as parent:
                        return leaf(parent)
            # Detect changed/replaced root/parent/leaf paths between snapshots;
            # correspondence at the second snapshot, not a claim of atomicity.
            stamp = observe()
            if observe() != stamp:
                raise MetadataUnavailable()
            return stamp
        finally:
            os.close(system_root)
    except (OSError, ValueError, UnicodeError, TypeError):
        raise MetadataUnavailable() from None


# The retained-root variant supports separate local mounts without resolving
# the absolute selected path during background observation. Physical block
# backing is NOT established by filesystem magic or a virtual PCI device.
# At present only proven tmpfs qualifies; ext-family/XFS/BTRFS, overlay,
# FUSE/NFS, remote/virtual/loop/dm and unqualified sysfs all remain held.
_TMPFS = 0x01021994
_MAX_MOUNTINFO = 256 * 1024
_ROOT_UNCERTAIN = 0x00000400 | 0x00000800 | 0x00002000 | 0x00004000 | 0x00008000


def _kernel_text(path, limit):
    with open(path, "rb") as source:
        data = source.read(limit + 1)
    if not data or len(data) > limit:
        raise MetadataUnavailable()
    return os.fsdecode(data)


def _mount_id(fd):
    rows = _kernel_text(f"/proc/self/fdinfo/{fd}", 4096).splitlines()
    values = [row.split(":",1)[1].strip() for row in rows if row.startswith("mnt_id:")]
    if len(values)!=1 or not values[0].isascii() or not values[0].isdigit():
        raise MetadataUnavailable()
    return int(values[0])


def _mount_path(raw):
    # proc mountinfo octal-escapes spaces, tabs, LF and backslash only.
    import re
    if re.search(r"\\(?!040|011|012|134)",raw):
        raise MetadataUnavailable()
    return re.sub(r"\\(040|011|012|134)",lambda m:chr(int(m[1],8)),raw)


def _current_mount(path, ident, dev, fd):
    """Resolve only kernel mount metadata, never the actual selected path."""
    from pathlib import PurePosixPath
    target=PurePosixPath(path)
    matches=[]
    for row in _kernel_text("/proc/self/mountinfo",_MAX_MOUNTINFO).splitlines():
        left,sep,right=row.partition(" - ")
        if not sep:
            raise MetadataUnavailable()
        fields=left.split(); tail=right.split()
        if len(fields)<6 or len(tail)<3 or not fields[0].isdigit() or not fields[1].isdigit():
            raise MetadataUnavailable()
        place=PurePosixPath(_mount_path(fields[4]))
        if not place.is_absolute():
            raise MetadataUnavailable()
        if target.is_relative_to(place):
            matches.append((len(place.parts),int(fields[0]),int(fields[1]),fields[2],tail[0]))
    if not matches:
        raise MetadataUnavailable()
    # Validate the visible top at EVERY covering mountpoint, not just
    # the longest pathname. A hidden child mount may remain in mountinfo
    # after an ancestor is overmounted; reject if the deepest candidate's
    # parent chain does not pass through each shallower visible top.
    all_ids={row[1]:row for row in matches}
    if len(all_ids)!=len(matches):
        raise MetadataUnavailable()
    previous=None
    for depth in sorted({row[0] for row in matches}):
        nearest=[row for row in matches if row[0]==depth]
        by_id={row[1]:row for row in nearest}
        tops=[row for row in nearest if row[1] not in {item[2] for item in nearest}]
        if len(tops)!=1:
            raise MetadataUnavailable()
        top=tops[0];chain=set();current=top
        while current is not None:
            if current[1] in chain:
                raise MetadataUnavailable()
            chain.add(current[1]);current=by_id.get(current[2])
        if len(chain)!=len(nearest):
            raise MetadataUnavailable()
        if previous is not None:
            current=top;ancestors=set()
            while current is not None and current[1]!=previous[1]:
                if current[1] in ancestors:
                    raise MetadataUnavailable()
                ancestors.add(current[1]);current=all_ids.get(current[2])
            if current is None:
                raise MetadataUnavailable()
        previous=top
    if (top[1],top[3],top[4])!=(ident,f"{os.major(dev)}:{os.minor(dev)}","tmpfs"):
        raise MetadataUnavailable()
    if _filesystem(fd)!=_TMPFS:
        raise MetadataUnavailable()


class _RootNotice:
    """Dedicated exact root identity watch, independent of ordinary leaf hints."""
    def __init__(self,fd):
        libc=_libc()
        create=libc.inotify_init1
        create.argtypes=(ctypes.c_int,);create.restype=ctypes.c_int
        add=libc.inotify_add_watch
        add.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_uint32);add.restype=ctypes.c_int
        self.fd=create(os.O_NONBLOCK|os.O_CLOEXEC)
        if self.fd<0:
            raise MetadataUnavailable()
        if add(self.fd,f"/proc/self/fd/{fd}".encode("ascii"),_ROOT_UNCERTAIN & (0x00000400|0x00000800))<0:
            self.close()
            raise MetadataUnavailable()

    def current(self):
        # Any event, overflow, ignored watch, unmount or unreadable FD is
        # terminal. No child paths/content read and no automatic rearm.
        if self.fd<0:return False
        try:
            os.read(self.fd,4096)
        except BlockingIOError:
            return True
        except OSError:
            return False
        return False

    def close(self):
        if self.fd>=0:
            fd,self.fd=self.fd,-1
            os.close(fd)


class RetainedLocalMetadataRoot:
    """Borrow the existing exact owner grant, never issue another authority.

    Capture ONLY in the existing explicit foreground selection/grant handler,
    while its already-open root descriptor and exact parent identity are live.
    Not called by ordinary Discovery yet. resolve_grant must be the trusted
    current owner resolver including active product, ingestion and lifecycle
    policy, not a renderer assertion. No absolute selected path is opened
    after capture; all checks use O_PATH and strict openat2 relative to root.
    """
    def __init__(self,foreground_root_fd,owner_root,expected_parent,target,grant,resolve_grant,clock):
        import hashlib
        from threading import Event,RLock
        if __package__:
            from .selected_file_watch import WatchGrant,WatchTarget,selection_digest,_validate_target
        else:
            from selected_file_watch import WatchGrant,WatchTarget,selection_digest,_validate_target
        self._closed=Event()
        self._lock=RLock()
        self._fd=-1
        self._notice=None
        self._grant=grant
        self._resolve=resolve_grant
        self._clock=clock
        try:
            if (not isinstance(owner_root,str) or not owner_root.startswith("/") or owner_root=="/"
                    or len(owner_root)>4096 or any(p in ("",".","..") for p in owner_root[1:].split("/"))
                    or not isinstance(grant,WatchGrant) or not isinstance(target,WatchTarget)
                    or grant.selection_digest!=selection_digest((target,))
                    or not _valid_identity(expected_parent) or not self._allowed()):
                raise MetadataUnavailable()
            _validate_target(target)
            self._path=owner_root
            self._parent=expected_parent
            self._parts=_parts(target.selected.path)
            # Convert already opened authorized directory to O_PATH, not dup
            # of a readable directory and not a fresh absolute resolution.
            self._fd=os.open(".",os.O_PATH|os.O_DIRECTORY|os.O_CLOEXEC|os.O_NOFOLLOW,dir_fd=foreground_root_fd)
            self._identity=_identity(self._fd)
            if self._identity!=_identity(foreground_root_fd):
                raise MetadataUnavailable()
            key=hashlib.sha256(f"{owner_root}:{self._identity[0]}:{self._identity[1]}".encode("utf-8")).hexdigest()
            if key!=grant.root_fingerprint:
                raise MetadataUnavailable()
            self._mnt=_mount_id(self._fd)
            if _mount_id(foreground_root_fd)!=self._mnt:
                raise MetadataUnavailable()
            self._validate_root_without_notice()
            self._notice=_RootNotice(self._fd)
            self._validate_root()
            stamp=self._observe()
            if stamp!=target.selected.stamp or not self._allowed():
                raise MetadataUnavailable()
        except Exception:
            self.close()
            raise MetadataUnavailable() from None

    def _allowed(self):
        from math import isfinite
        try:
            now=self._clock()
            return (not self._closed.is_set() and type(now) in (int,float) and isfinite(now)
                    and 0<=now<self._grant.expires_at and self._resolve()==self._grant)
        except Exception:
            return False

    def _validate_root_without_notice(self):
        if (not self._allowed() or self._fd<0 or _identity(self._fd)!=self._identity
                or _mount_id(self._fd)!=self._mnt
                or os.readlink(f"/proc/self/fd/{self._fd}")!=self._path):
            raise MetadataUnavailable()
        _current_mount(self._path,self._mnt,self._identity[0],self._fd)

    def _validate_root(self):
        self._validate_root_without_notice()
        if self._notice is None or not self._notice.current():
            raise MetadataUnavailable()

    def _observe(self):
        def leaf(parent):
            if (_identity(parent)!=self._parent or _mount_id(parent)!=self._mnt
                    or _filesystem(parent)!=_TMPFS):
                raise MetadataUnavailable()
            with _open_beneath(parent,self._parts[-1]) as fd:
                info=os.fstat(fd)
                if __package__:
                    from .selected_files import MAX_FILE
                else:
                    from selected_files import MAX_FILE
                if (_mount_id(fd)!=self._mnt or _filesystem(fd)!=_TMPFS
                        or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
                        or not 0<=info.st_size<=MAX_FILE):
                    raise MetadataUnavailable()
                return _stamp(info)
        if len(self._parts)==1:
            return leaf(self._fd)
        with _open_beneath(self._fd,"/".join(self._parts[:-1]),directory=True) as parent:
            return leaf(parent)

    def metadata(self):
        with self._lock:
            try:
                self._validate_root()
                stamp=self._observe()
                self._validate_root()
                if self._observe()!=stamp:
                    raise MetadataUnavailable()
                self._validate_root()
                return stamp
            except Exception:
                self.close()
                raise MetadataUnavailable() from None

    def invalidate(self):
        # Nonblocking admission fence. No worker-terminal or descriptor-close
        # claim; the native owner must still observe actual completion.
        self._closed.set()

    def close(self):
        # Invalidate admission before waiting for a current metadata check.
        # Native adapter still needs actual bounded worker terminal proof.
        self.invalidate()
        with self._lock:
            try:
                if self._notice is not None:
                    notice,self._notice=self._notice,None
                    notice.close()
            finally:
                if self._fd>=0:
                    fd,self._fd=self._fd,-1
                    os.close(fd)

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()
