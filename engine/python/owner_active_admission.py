"""Private active-only owner admission cut; not a scheduler or app route.

The future owner loop must already own the current lifecycle/channel and
serialize these actions. Inactive ordinary serve_hello is unchanged. While
active, never parse or dispatch a public ordinary request: even authenticated
requests may have unbounded service cost. Native lifecycle/parent/expiry are
returned first, without marking a lease or worker complete.
"""
from dataclasses import dataclass
from math import ceil, isfinite
import os
import select
import socket
import time

MAX_POLL_MS = 25
_INPUT = select.POLLIN | select.POLLHUP | select.POLLERR | select.POLLNVAL
_FAILURE = select.POLLHUP | select.POLLERR | select.POLLNVAL


class AdmissionHeld(ValueError):
    pass


def _require(ok):
    if not ok:
        raise AdmissionHeld('Active owner admission unavailable.')


def _boot():
    value=time.clock_gettime(time.CLOCK_BOOTTIME)
    _require(isfinite(value) and value>=0)
    return value


@dataclass(frozen=True)
class Priority:
    parent_end: bool = False
    native_lost: bool = False
    authority_due: bool = False
    native_ready: bool = False
    ordinary_refused: bool = False

    @property
    def urgent(self):
        return self.parent_end or self.native_lost or self.authority_due or self.native_ready


def _observe_priority(descriptors, authority_deadline, wait):
    parent,native,peer,ordinary=descriptors
    poll=select.poll()
    for fd in descriptors:poll.register(fd,_INPUT)
    try:
        events=dict(poll.poll(wait))
        _require(all(fd in descriptors and mask&~_INPUT==0 for fd,mask in events.items()))
        return Priority(parent_end=bool(events.get(parent,0)),
                        native_lost=bool(events.get(peer,0) or events.get(native,0)&_FAILURE),
                        authority_due=authority_deadline is not None and _boot()>=authority_deadline,
                        native_ready=bool(events.get(native,0)&select.POLLIN) and not bool(events.get(native,0)&_FAILURE or events.get(peer,0))), events.get(ordinary,0)
    except (OSError,ValueError,OverflowError):
        raise AdmissionHeld('Active owner admission unavailable.') from None


def active_step(parent_fd, channel_fd, peer_pidfd, listener, authority_deadline):
    """One bounded observation/refusal; no ordinary callback exists here.

    Inputs are exact trusted owner process descriptors, never path or IPC
    payload. Listener is already owned and nonblocking for the active scope;
    the caller must restore its previous mode only after actual lease/worker
    terminal release, before re-entering the original inactive loop.

    Handle urgent fields in order: parent/lost fence, expiry fence, then
    native event (if still valid). If both expiry and native are present, do
    not drop either. A timeout or connection close is never a terminal ACK.
    The short poll cap limits awake-loop latency; CLOCK_BOOTTIME is sampled
    again after the poll. Actual pre-sleep fencing is a separate prerequisite.
    """
    _require(isinstance(listener,socket.socket) and listener.family==socket.AF_UNIX
             and listener.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM
             and listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)==1
             and not listener.getblocking())
    descriptors=(parent_fd,channel_fd,peer_pidfd,listener.fileno())
    _require(all(type(fd) is int and fd>=0 for fd in descriptors) and len(set(descriptors))==4)
    _require(authority_deadline is None or type(authority_deadline) in (float,int)
             and isfinite(authority_deadline) and authority_deadline>=0)
    now=_boot()
    wait=MAX_POLL_MS if authority_deadline is None else ceil(max(0,min(MAX_POLL_MS/1000,authority_deadline-now))*1000)
    result,ordinary_mask=_observe_priority(descriptors,authority_deadline,wait)
    if result.urgent or not ordinary_mask:
        return result
    # Fresh nonblocking recheck before handling an already queued connection.
    # A concurrently arriving native event cannot wait on parsing/ordinary
    # activity: only one accept+close kernel operation follows this recheck.
    result,ordinary_mask=_observe_priority(descriptors,authority_deadline,0)
    if result.urgent or not ordinary_mask:
        return result
    _require(ordinary_mask==select.POLLIN)
    try:
        stream,_=listener.accept()
    except BlockingIOError:
        return result
    except OSError:
        raise AdmissionHeld('Active owner admission unavailable.') from None
    # No read, write, authentication, dispatch or status/proof fabrication.
    # Existing clients see their normal connection-closed failure. A future
    # narrow authenticated status/stop route must be separately bounded.
    with stream:
        pass
    return Priority(ordinary_refused=True)
