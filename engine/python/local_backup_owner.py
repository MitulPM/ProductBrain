"""Ordinary owner-only integrity inspection and recovery of sealed native backups.

A backup is never opened as a live workspace. A separately retained manifest
fingerprint authenticates the exact inventory; the active files are recovered
only into a new directory. Historical approval/check/verification bytes remain
non-authoritative. Paths arrive from native folder selectors, not the renderer.
"""
from contextlib import contextmanager
from hashlib import sha256
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
from uuid import uuid4

if __package__:
    from . import workspace_recovery as recovery
else:
    import workspace_recovery as recovery

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_TARGET = "ProductBrain-recovered"
_MANIFEST_MAX = 8192
_LOCK = ".productbrain.writer"


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, stat.S_IMODE(info.st_mode))


def _selection(value):
    if type(value) is not dict or set(value) != {"path", "device", "inode", "uid", "mode"}:
        raise ValueError("A native folder selection is required.")
    if type(value["path"]) is not str or any(type(value[k]) is not int or value[k] < 0
            for k in ("device", "inode", "uid", "mode")):
        raise ValueError("Invalid selected folder identity.")
    root = Path(value["path"])
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("Choose an exact local folder.")
    return root, tuple(value[k] for k in ("device", "inode", "uid", "mode"))


@contextmanager
def _directory(selected):
    root, expected = selected
    # Open every component without following links, rather than reopening a
    # resolved textual path after native selection.
    fd = os.open(root.anchor, _DIRECTORY)
    try:
        for component in root.parts[1:]:
            next_fd = os.open(component, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        info = os.fstat(fd)
        if _identity(info) != expected or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Choose an unchanged private folder.")
        yield fd
    finally:
        os.close(fd)


def _same_selection(selected, fd):
    with _directory(selected) as candidate:
        if _identity(os.fstat(candidate)) != _identity(os.fstat(fd)):
            raise ValueError("Selected folder changed.")


def _sealed(dir_fd, name, limit, *, allow_empty=False):
    fd = os.open(name, _READ, dir_fd=dir_fd)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
            or info.st_nlink != 1 or not (0 if allow_empty else 1) <= info.st_size <= limit):
        os.close(fd)
        raise ValueError("Backup file is not a bounded private regular file.")
    return fd, info


def _unchanged(dir_fd, name, fd, original):
    current = os.fstat(fd)
    resolved = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    def signature(info):
        return (_identity(info), info.st_size, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)
    if signature(current) != signature(original) or signature(resolved) != signature(original):
        raise ValueError("Backup changed during verification.")


def _read_file(dir_fd, name, limit, output=None):
    fd, original = _sealed(dir_fd, name, limit)
    digest = sha256()
    chunks = [] if output is None and name == recovery.MANIFEST else None
    total = 0
    try:
        while True:
            chunk = os.read(fd, min(1024 * 1024, limit+1-total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("Backup file exceeds its supported limit.")
            digest.update(chunk)
            if chunks is not None:
                chunks.append(chunk)
            if output is not None:
                output.write(chunk)
        if total != original.st_size:
            raise ValueError("Backup file changed size.")
        _unchanged(dir_fd, name, fd, original)
        return digest.hexdigest(), b"".join(chunks) if chunks is not None else None
    finally:
        os.close(fd)


def _manifest(source, expected):
    digest, raw = _read_file(source, recovery.MANIFEST, _MANIFEST_MAX)
    if not _HEX.fullmatch(expected) or digest != expected:
        raise ValueError("Independent manifest fingerprint does not match.")
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("Duplicate manifest key.")
            value[key] = item
        return value
    data = json.loads(raw, object_pairs_hook=pairs)
    if type(data) is not dict or set(data) != {"format", "files"} or type(data["format"]) is not int or data["format"] != recovery.MANIFEST_FORMAT:
        raise ValueError("Unsupported manifest format.")
    files = data["files"]
    if (type(files) is not dict or recovery.ACTIVE[0] not in files or not set(files)<=set(recovery.ACTIVE+recovery.HISTORICAL)
            or any(type(value) is not str or not _HEX.fullmatch(value) for value in files.values())):
        raise ValueError("Unsupported backup inventory.")
    entries = set(os.listdir(source))
    if entries not in ({recovery.MANIFEST, *files}, {recovery.MANIFEST, _LOCK, *files}):
        raise ValueError("Unexpected backup file; nothing restored.")
    if _LOCK in entries:
        # Existing CLI restore may leave its empty lock marker. Never copy it.
        lock, info = _sealed(source, _LOCK, 0, allow_empty=True)
        os.close(lock)
        if stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("Unrecognized backup lock marker.")
    return files


def _copy_verified(source, expected, stage, *, stage_fd=None):
    files = _manifest(source, expected)
    own_fd = stage_fd is None
    if own_fd:
        stage_fd = os.open(stage, _DIRECTORY)
    history_fd = None
    try:
        os.mkdir("historical-not-authority", mode=0o700, dir_fd=stage_fd)
        history_fd = os.open("historical-not-authority", _DIRECTORY, dir_fd=stage_fd)
        for name, digest in sorted(files.items(),key=lambda item:recovery._inventory_order(item[0])):
            output_dir = stage_fd if name in recovery.ACTIVE else history_fd
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=output_dir)
            with os.fdopen(fd, "w+b") as output:
                observed, _ = _read_file(source, name, recovery.LIMIT, output)
                if digest != observed:
                    raise ValueError("Backup bytes do not match the retained manifest.")
                output.flush()
                os.fsync(output.fileno())
                identity = _identity(os.fstat(fd))
                # Resolve only the private staging copy for the existing
                # SQLite validator. Both writer and later chmod are anchored
                # by descriptors; confirm the exact inode before and after.
                destination = (Path(f"/proc/self/fd/{output_dir}") / name).resolve(strict=True)
                if _identity(destination.lstat()) != identity:
                    raise ValueError("Staging database identity changed.")
                recovery._validate(destination,name,active_root=Path(f"/proc/self/fd/{stage_fd}").resolve(strict=True))
                if (_identity(os.stat(name,dir_fd=output_dir,follow_symlinks=False)) != identity
                        or _read_file(output_dir,name,recovery.LIMIT)[0] != digest):
                    raise ValueError("Staging database changed.")
                if name in recovery.HISTORICAL:
                    os.fchmod(fd,0o400)
                os.fsync(fd)
        if _manifest(source, expected) != files:
            raise ValueError("Backup manifest changed.")
        for name,digest in sorted(files.items()):
            if _read_file(source,name,recovery.LIMIT)[0] != digest:
                raise ValueError("Backup changed during verification.")
        if (_identity(os.stat("historical-not-authority",dir_fd=stage_fd,follow_symlinks=False)) != _identity(os.fstat(history_fd))
                or set(os.listdir(stage_fd)) != ({name for name in files if name in recovery.ACTIVE}|{"historical-not-authority"})
                or set(os.listdir(history_fd)) != {name for name in files if name in recovery.HISTORICAL}):
            raise ValueError("Recovery staging inventory changed.")
        for name,digest in sorted(files.items()):
            output_dir=stage_fd if name in recovery.ACTIVE else history_fd
            if (_read_file(output_dir,name,recovery.LIMIT)[0] != digest
                    or stat.S_IMODE(os.stat(name,dir_fd=output_dir,follow_symlinks=False).st_mode) != (0o400 if name in recovery.HISTORICAL else 0o600)):
                raise ValueError("Recovery staging bytes or permissions changed before publication.")
        os.fsync(history_fd)
        os.fsync(stage_fd)
        return files
    finally:
        if history_fd is not None:
            os.close(history_fd)
        if own_fd:
            os.close(stage_fd)


def _publish(parent, stage_name):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(parent, os.fsencode(stage_name), parent, os.fsencode(_TARGET), 1):
        raise OSError(ctypes.get_errno(), "Choose a destination without an existing recovery folder.")
    os.fsync(parent)


def _separate(first, second):
    return first != second and first not in second.parents and second not in first.parents


_FAILURES = (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error)


class LocalBackupOwner:
    def __init__(self, workspace):
        self.workspace = Path(workspace).resolve(strict=True)
        self.pending = None

    def close(self):
        self.pending = None
        return {"state": "cancelled"}

    def inspect(self, payload):
        self.close()
        try:
            if payload is None:
                return {"state": "cancelled"}
            if type(payload) is not dict or set(payload) != {"selection", "fingerprint"}:
                raise ValueError("Select the backup and retained fingerprint.")
            selected = _selection(payload["selection"])
            fingerprint = payload["fingerprint"]
            if type(fingerprint) is not str or not _HEX.fullmatch(fingerprint) or not _separate(selected[0], self.workspace):
                raise ValueError("Choose a separate sealed backup and retained fingerprint.")
            with _directory(selected) as source, tempfile.TemporaryDirectory(prefix="pb-recovery-check-") as temp:
                files = _copy_verified(source, fingerprint, Path(temp).resolve())
                _same_selection(selected, source)
            ticket = uuid4().hex
            self.pending = (ticket, selected, fingerprint, files)
            return {"state":"backup_verified", "ticket":ticket, "fingerprint":fingerprint, "folder":selected[0].name,
                    "active_count":sum(name in recovery.ACTIVE for name in files),
                    "historical_count":sum(name in recovery.HISTORICAL for name in files),
                    "destination_name":_TARGET, "authority_restored":False}
        except _FAILURES:
            return {"state":"unavailable"}

    def restore(self, payload):
        pending, self.pending = self.pending, None
        try:
            if payload is None:
                return {"state":"cancelled"}
            if (pending is None or type(payload) is not dict or set(payload)!={"ticket","fingerprint","choice","destination"}
                    or (payload["ticket"],payload["fingerprint"],payload["choice"])!=(pending[0],pending[2],"restore_private_copy")):
                raise ValueError("Inspect and confirm this exact backup first.")
            _, selected, fingerprint, expected = pending
            destination = _selection(payload["destination"])
            # A sibling parent can be a legitimate selected recovery location;
            # its fixed new child must not overlap active workspace or backup.
            final = destination[0] / _TARGET
            if not _separate(final, self.workspace) or not _separate(final, selected[0]) or destination[0] == selected[0] or destination[0].is_relative_to(selected[0]):
                raise ValueError("Choose a separate destination.")
            if destination[0] == self.workspace or destination[0].is_relative_to(self.workspace):
                raise ValueError("Never recover inside the active workspace.")
            with _directory(selected) as source, _directory(destination) as parent:
                if _TARGET in os.listdir(parent):
                    raise ValueError("Recovery never replaces a folder.")
                stage_name = ".pb-recovery-"+uuid4().hex
                os.mkdir(stage_name, 0o700, dir_fd=parent)
                stage_fd = os.open(stage_name, _DIRECTORY, dir_fd=parent)
                stage = Path(f"/proc/self/fd/{stage_fd}")
                try:
                    files = _copy_verified(source, fingerprint, stage,stage_fd=stage_fd)
                    if files != expected:
                        raise ValueError("Previously inspected inventory changed.")
                    _same_selection(selected, source)
                    _same_selection(destination, parent)
                    if _identity(os.stat(stage_name,dir_fd=parent,follow_symlinks=False)) != _identity(os.fstat(stage_fd)):
                        raise ValueError("Recovery staging identity changed.")
                    _publish(parent, stage_name)
                finally:
                    try:
                        if _identity(os.stat(stage_name,dir_fd=parent,follow_symlinks=False)) == _identity(os.fstat(stage_fd)):
                            shutil.rmtree(stage_name, dir_fd=parent)
                    except FileNotFoundError:
                        pass
                    os.close(stage_fd)
            return {"state":"recovered_without_authority", "folder":_TARGET, "authority_restored":False,
                    "fingerprint":fingerprint}
        except _FAILURES:
            return {"state":"unavailable"}
