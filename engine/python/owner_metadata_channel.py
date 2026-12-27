"""Private native lifecycle receive boundary; no launcher or app activation.

Only a future reviewed native supervisor may create the socketpair and supply
its exact live PID. No pathname listener, renderer input, parent-stdin command,
or grant issuance. The owner loop remains the sole authority and calls step()
only when the private channel is readable. A pending ACK is not quiescence.
"""
import array
import os
import select
import socket
import struct
from threading import get_ident

if __package__:
    from .owner_metadata_events import Held, MAX_FRAME, OwnerMetadataEvents, require
else:
    from owner_metadata_events import Held, MAX_FRAME, OwnerMetadataEvents, require

_CREDENTIALS = struct.Struct('3i')


class NativeOwnerChannel:
    def __init__(self, channel, peer_pid, bridge):
        # Caller owns the exact process handle before binding; pidfd pins the
        # already launched process, not a PID received from the wire.
        require(isinstance(bridge, OwnerMetadataEvents) and get_ident() == bridge.thread)
        require(type(peer_pid) is int and peer_pid > 1 and channel.family == socket.AF_UNIX
                and channel.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_SEQPACKET)
        self.bridge = bridge
        self.peer = (peer_pid, os.geteuid(), os.getegid())
        self.pidfd = os.pidfd_open(peer_pid)
        self.channel = channel
        self.closed = False
        try:
            self.channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            self.channel.setblocking(False)
            require(self._live())
        except BaseException:
            self.close()
            raise

    def _live(self):
        poll = select.poll()
        poll.register(self.pidfd, select.POLLIN | select.POLLHUP | select.POLLERR)
        return not poll.poll(0)

    def fileno(self):
        return self.channel.fileno()

    def step(self):
        require(get_ident() == self.bridge.thread and not self.closed)
        try:
            require(self._live())
            try:
                raw, ancillary, flags, _ = self.channel.recvmsg(MAX_FRAME + 1,
                    socket.CMSG_SPACE(_CREDENTIALS.size) + socket.CMSG_SPACE(4 * 4),
                    socket.MSG_CMSG_CLOEXEC)
            except BlockingIOError:
                return False
            # Unexpected SCM_RIGHTS may install FDs even when the frame is
            # invalid/truncated. Close every returned complete descriptor.
            for level, kind, data in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    descriptors = array.array('i')
                    descriptors.frombytes(data[:len(data) // descriptors.itemsize * descriptors.itemsize])
                    for fd in descriptors:
                        os.close(fd)
            require(0 < len(raw) <= MAX_FRAME and not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC)
                    and ancillary == [(socket.SOL_SOCKET, socket.SCM_CREDENTIALS,
                                       _CREDENTIALS.pack(*self.peer))] and self._live())
            reply = self.bridge.event(raw)
            require(self._live() and self.channel.send(reply, socket.MSG_NOSIGNAL) == len(reply))
            return True
        except (Held, OSError, ValueError):
            self.close()
            raise Held('Local lifecycle channel unavailable.') from None

    def finish(self):
        # Only the authenticated completed protocol may preserve the resume
        # review-required projection. On any other close, fence as loss.
        require(not self.closed and self.bridge.phase in ('terminal','released')
                and (self.bridge.phase == 'terminal' or self.bridge.fence_event == 'stop'))
        self._close(False)

    def close(self):
        self._close(True)

    def _close(self, lost):
        require(get_ident() == self.bridge.thread)
        if not self.closed:
            self.closed = True
            try:
                if lost:self.bridge.closed()
            finally:
                try:
                    self.channel.close()
                finally:
                    os.close(self.pidfd)
