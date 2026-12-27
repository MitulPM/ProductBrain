"""Owner runtime coordination for future local metadata-only observation.

No bus, inhibitor acquisition, thread, timer, filesystem access or grant
issuance. No IPC operation admits these methods. The native owner must prove
the actual logind/inhibitor and mount/backing boundary before activation.
This reducer is not a substitute for those qualifications.
"""
from dataclasses import dataclass
from math import isfinite

if __package__:
    from .selected_file_watch import WatchGrant
else:
    from selected_file_watch import WatchGrant

INTERVAL_SECONDS = 60


@dataclass(frozen=True)
class MetadataCheck:
    grant: WatchGrant
    epoch: int
    lifecycle: object


class OwnerMetadataLifecycle:
    """Single owner-loop reducer; all calls serialized on that loop.

    'lifecycle' is an opaque identity from the future trusted native adapter,
    never renderer input. The adapter owns the real inhibitor FD and must
    confirm terminal worker exit before acknowledging quiescence. The reducer
    never treats elapsed time or a callback's return as a stopped worker.
    """
    def __init__(self):
        self.phase = "off"
        self.window = "visible"
        self.epoch = 0
        self._grant = self._lifecycle = self._active = self._inhibitor = None
        self._stopping = None
        self.last = self.next = None
        self._quit = False
        self._termination = None
        self._local_link = "unknown"

    def _current(self, now, grant, lifecycle, resolve_grant, filesystem_current):
        try:
            return (type(now) in (int,float) and isfinite(now) and 0 <= now < grant.expires_at
                    and resolve_grant() == grant and lifecycle is self._lifecycle
                    and filesystem_current(grant) is True)
        except Exception:
            return False

    def enable(self, grant, lifecycle, now, resolve_grant, filesystem_current):
        # Internal owner-only call only after an explicit Settings choice,
        # qualified native pre-sleep+delay-inhibitor and local FS proof.
        # Existing Discovery grant is borrowed, never copied or re-issued.
        if (self._termination is not None or self._quit or self.phase != "off" or self.window != "visible"
                or self._stopping is not None or self._inhibitor is not None or not isinstance(grant,WatchGrant)
                or lifecycle is None):
            return False
        self._lifecycle = lifecycle
        if not self._current(now,grant,lifecycle,resolve_grant,filesystem_current):
            self._lifecycle = None
            return False
        self.epoch += 1
        self._grant = grant
        self._inhibitor = lifecycle
        self.phase = "awake"
        self.last = None
        self.next = self._next_due(now)
        return True

    def _next_due(self, now):
        due=now+INTERVAL_SECONDS
        return due if self._grant is not None and due<self._grant.expires_at else None

    def authority_deadline(self):
        # Private owner-loop deadline, independent of the observation cadence.
        # The adapter must arm this even while the exact worker is active.
        return self._grant.expires_at if self.phase == "awake" else None

    def authority_tick(self, now, lifecycle, resolve_grant, filesystem_current):
        if self.phase != "awake":
            return "unchanged"
        if not self._current(now,self._grant,lifecycle,resolve_grant,filesystem_current):
            return self.stop("authority_lost")
        return "unchanged"

    def _fence(self):
        self.epoch += 1
        if self._active is not None:
            self._stopping = self._active
            self._active = None
        self.next = None
        return "cancel_and_wait" if self._stopping is not None else "quiescent"

    def stop(self, reason="off"):
        # Existing Discovery revocation, ingestion pause, product/profile
        # switch, close/quit and adapter loss all call this before dropping
        # the authority. Native adapter must handle the returned stop action.
        action = self._fence()
        self._grant = self._lifecycle = None
        self.last = None
        self.phase = "off"
        if reason in ("close","quit"):
            self.window = "closed"
            if self._termination!="quit":self._termination=reason
        if reason == "quit":
            self._quit = True
        return action

    def set_window(self, event):
        if self._termination is not None:
            if event=="quit" and self._termination!="quit":
                return self.stop("quit")
            return "quiescent"
        if event in ("show","hide"):
            self.window = "visible" if event == "show" else "hidden"
            return "unchanged"
        if event in ("close","quit"):
            # Preserve current native close and quit semantics. A future
            # explicit close-to-resident option requires a reachable Quit.
            return self.stop(event)
        return self.stop("unknown_window")

    def observe_local_link(self, status):
        # Trusted native local kernel metadata, never an Internet probe.
        # Local metadata polling has no external path, so a missing link
        # doesn't grant, revoke or schedule any external action.
        self._local_link=status if status in ("local_link","no_active_link","unknown") else "unknown"

    def prepare(self, now, lifecycle, resolve_grant, filesystem_current):
        if self.phase != "awake" or self._active or self._stopping:
            return None
        if not self._current(now,self._grant,lifecycle,resolve_grant,filesystem_current):
            self.stop("authority_lost")
            return None
        if self.next is None or now < self.next:
            return None
        self.epoch += 1
        self._active = MetadataCheck(self._grant,self.epoch,lifecycle)
        return self._active

    def before_metadata(self, token, now, lifecycle, resolve_grant, filesystem_current):
        if token is not self._active or self.phase != "awake":
            return False
        if not self._current(now,self._grant,lifecycle,resolve_grant,filesystem_current):
            self.stop("authority_lost")
            return False
        return True

    def metadata_finished(self, token, now, lifecycle, resolve_grant, filesystem_current):
        # Called only once the exact owned metadata check has terminated.
        # No content or result body is accepted. Native adapter must pass
        # successful metadata-only check here, never an error or late result.
        if not self.before_metadata(token,now,lifecycle,resolve_grant,filesystem_current):
            return False
        self._active = None
        self.last = now
        self.next = self._next_due(now)
        return True

    def preparing_sleep(self, lifecycle):
        if self.phase != "awake" or lifecycle is not self._lifecycle:
            return self.stop("untrusted_sleep")
        self.phase = "preparing"
        return self._fence()

    def worker_stopped(self, token):
        # Exact terminal owned-worker acknowledgement, not cancellation
        # request or completion notification. Stale token cannot quiesce.
        if token is not self._stopping or token is None:
            return False
        self._stopping = None
        return True

    def native_lifecycle_bound(self,lifecycle):
        # Internal channel constructor only, never a renderer claim.
        return (lifecycle is not None and lifecycle is self._lifecycle and lifecycle is self._inhibitor
                and self.phase=='awake' and self._termination is None)

    def inhibitor_releasable(self, lifecycle):
        # Adapter releases the delay inhibitor ONLY after admission fenced and
        # worker terminal proof; timeout/loss destroys authority, not proof.
        return (lifecycle is not None and lifecycle is self._inhibitor
                and self.phase in ("preparing","off") and self._stopping is None)

    def inhibitor_released(self, lifecycle):
        # Native adapter confirms actual close of its exact FD after quiescence.
        # This is no permission to resume or issue another grant.
        if not self.inhibitor_releasable(lifecycle):
            return False
        self._inhibitor = None
        return True

    def resume(self, lifecycle):
        if (self.phase != "preparing" or lifecycle is not self._lifecycle
                or self._stopping is not None or self._inhibitor is not None):
            self.stop("untrusted_resume")
            return False
        # No catch-up or automatically renewed authority. Require new
        # explicit owner opt-in after actual resume and fresh adapter lease.
        self.stop("resume_recheck")
        self.phase = "resume_review_required"
        return True

    def review_again(self):
        if self.phase != "resume_review_required" or self._termination is not None or self._quit:
            return False
        self.phase = "off"
        return True

    def status(self):
        # No raw grant ID, path, scope identity or content leaves the reducer.
        return {"phase":self.phase,"window":self.window,"last":self.last,"next":self.next,
                "termination":self._termination,"local_link":self._local_link,
                "scope":"selected_local_source" if self._grant is not None else "none",
                "worker_stop_pending":self._stopping is not None,
                "inhibitor_release_pending":self.phase in ("preparing","off") and self._inhibitor is not None}
