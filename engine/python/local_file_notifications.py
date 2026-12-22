"""Linux metadata-only hints for one already authorized, pinned selected leaf.

No directory enumeration, content reads, worker, timer, arbitrary path, or
provider. A hint never grants authority or proves that bytes changed.
"""
import ctypes
import os
import stat
import struct
from weakref import finalize

_EVENT = struct.Struct("iIII")
_MODIFY = 0x00000002
_ATTRIB = 0x00000004
_CLOSE_WRITE = 0x00000008
_DELETE_SELF = 0x00000400
_MOVE_SELF = 0x00000800
_OVERFLOW = 0x00004000
_IGNORED = 0x00008000
_UNCERTAIN = _DELETE_SELF | _MOVE_SELF | _OVERFLOW | _IGNORED
_CHANGE = _MODIFY | _ATTRIB | _CLOSE_WRITE | _UNCERTAIN
_MAX_DRAIN = 4


class LeafNotifications:
    def __init__(self, leaf_fd):
        if not stat.S_ISREG(os.fstat(leaf_fd).st_mode):
            raise OSError("Selected notification target is unavailable.")
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            create, add = libc.inotify_init1, libc.inotify_add_watch
            create.argtypes, create.restype = (ctypes.c_int,), ctypes.c_int
            add.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
            add.restype = ctypes.c_int
            fd = create(os.O_NONBLOCK | os.O_CLOEXEC)
        except (AttributeError, OSError):
            raise OSError("Local file notifications are unavailable.") from None
        if fd < 0:
            raise OSError("Local file notifications are unavailable.")
        self._fd = fd
        self._close = finalize(self, os.close, fd)
        # The caller has verified an O_NOFOLLOW regular leaf beneath the same
        # pinned selected parent. No external pathname is passed to inotify.
        self._watch = add(fd, f"/proc/self/fd/{leaf_fd}".encode("ascii"),
                          _MODIFY | _ATTRIB | _CLOSE_WRITE | _DELETE_SELF | _MOVE_SELF)
        if self._watch < 0:
            self.close()
            raise OSError("Selected notification target is unavailable.")

    def close(self):
        self._close()

    def drain(self):
        """Bounded nonblocking metadata drain; return (hint, rearm_required)."""
        if not self._close.alive:
            return False, True
        changed = rearm = False
        for _ in range(_MAX_DRAIN):
            try:
                raw = os.read(self._fd, 4096)
            except BlockingIOError:
                return changed, rearm
            except OSError:
                return True, True
            if not raw:
                return True, True
            offset = 0
            while offset < len(raw):
                if len(raw) - offset < _EVENT.size:
                    return True, True
                target, mask, _, name_length = _EVENT.unpack_from(raw, offset)
                offset += _EVENT.size
                # A leaf watch has no child names. Refuse unexpected data;
                # do not parse, retain or disclose any pathname.
                if name_length or target not in (self._watch, -1):
                    return True, True
                changed |= bool(mask & _CHANGE)
                rearm |= bool(mask & _UNCERTAIN)
        # A flooded queue requires an explicit stable read, not unbounded
        # metadata work or a claim that all modifications were observed.
        return True, True
