"""Linux workspace ownership primitive. Does not read product records."""
from contextlib import contextmanager
from errno import EACCES, EAGAIN
import fcntl
import os
from pathlib import Path
import stat


class UnsafeWorkspace(ValueError):
    """The selected workspace is not a private directory."""


class WorkspaceBusy(RuntimeError):
    """Another process already holds the workspace's writer authority."""


def _open_directory(directory):
    # Resolve against the selected existing workspace, then open each directory
    # component without following any subsequently substituted symlink.
    path = Path(directory).resolve(strict=True)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path.anchor, flags)
    try:
        for name in path.parts[1:]:
            next_fd = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def own_workspace(directory):
    """Hold the one writer lock for an existing private workspace directory.

    Retain the lock file after use: removing it could let two owners hold
    locks on distinct inodes. The directory descriptor remains open until
    the caller has completed cleanup.
    """
    try:
        dir_fd = _open_directory(directory)
    except (OSError, RuntimeError) as exc:
        raise UnsafeWorkspace("The selected workspace directory cannot be opened.") from exc
    lock_fd = None
    try:
        info = os.fstat(dir_fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise UnsafeWorkspace("Select a private workspace owned by your account.")
        try:
            lock_fd = os.open(
                ".productbrain.writer", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
                | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=dir_fd,
            )
        except OSError as exc:
            raise UnsafeWorkspace("The workspace writer lock cannot be opened.") from exc
        info = os.fstat(lock_fd)
        if (
            not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
        ):
            raise UnsafeWorkspace("The workspace writer lock is not private and regular.")
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (EACCES, EAGAIN):
                raise WorkspaceBusy("Another process owns this workspace.") from exc
            raise
        yield dir_fd
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(dir_fd)
