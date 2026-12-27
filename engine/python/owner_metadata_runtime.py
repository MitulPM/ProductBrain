"""Private owner-loop worker coordination for metadata-only monitoring.

No native lifecycle transport, timer, IPC, grant issuance, content reads, or
automatic ingestion. The future native owner must establish the real logind
inhibitor and verified lifecycle before invoking this adapter. The reducer
continues to own admission and exact terminal acknowledgement.
"""
from dataclasses import dataclass
from threading import Event, Thread

if __package__:
    from .owner_metadata_lifecycle import OwnerMetadataLifecycle
else:
    from owner_metadata_lifecycle import OwnerMetadataLifecycle


@dataclass
class _Worker:
    token: object
    cancel: Event
    terminal: Event
    result: list
    thread: Thread


class OwnerMetadataRuntime:
    def __init__(self, policy, now, resolve_grant, scope_current):
        if not isinstance(policy, OwnerMetadataLifecycle):
            raise ValueError("Owner policy unavailable.")
        self.policy=policy
        self.now=now
        self.resolve=resolve_grant
        self.scope_current=scope_current
        self._root=None
        self._baseline=None
        self._worker=None
        self._changed=False
        self._cleanup_pending=False

    def admit(self, root, baseline, grant, lifecycle):
        """Owner-only after explicit choice and actual trusted native lease."""
        if self._root is not None or self._worker is not None:
            return False
        if not self.policy.enable(grant,lifecycle,self.now(),self.resolve,self.scope_current):
            # Take responsibility for the exact retained root even if native
            # admission fails; no later enable while cleanup is unconfirmed.
            self._root=root
            self._fence_root()
            return False
        self._root=root
        self._baseline=baseline
        self._changed=False
        return True

    def dispatch(self,lifecycle):
        """Called by the future owner clock; never schedules itself."""
        if self._root is None or self._worker is not None:
            return False
        token=self.policy.prepare(self.now(),lifecycle,self.resolve,self.scope_current)
        if token is None:
            if self.policy.phase!="awake":
                self._fence_root()
            return False
        if not self.policy.before_metadata(token,self.now(),lifecycle,self.resolve,self.scope_current):
            self.policy.worker_stopped(token)  # No thread was started.
            self._fence_root()
            return False
        root=self._root;cancel=Event();terminal=Event();result=[]
        def run():
            try:
                if not cancel.is_set():
                    stamp=root.metadata()
                    if not cancel.is_set():
                        result.append(stamp)
            except Exception:
                pass
            finally:
                terminal.set()
        thread=Thread(target=run,name="productbrain-metadata",daemon=False)
        worker=_Worker(token,cancel,terminal,result,thread)
        self._worker=worker
        try:
            thread.start()
        except RuntimeError:
            self.policy.stop("worker_start_failed")
            # A fresh Thread with no assigned identity and not alive has
            # provably not started. Otherwise preserve the exact pending
            # worker until actual terminal Event + join evidence arrives.
            if thread.ident is None and not thread.is_alive():
                self._worker=None
                self.policy.worker_stopped(token)
            self._fence_root()
            return False
        return True

    def _fence_root(self):
        # Set cancellation and admission fences immediately, not a blocking
        # descriptor close while the exact worker is still running.
        self._changed=False
        if self._worker is not None:self._worker.cancel.set()
        if self._root is not None:
            self._cleanup_pending=True
            try:
                self._root.invalidate()
                if self._worker is None:
                    self._root.close()
                    self._root=None;self._baseline=None;self._cleanup_pending=False
            except Exception:
                # Authority is already fenced. Retain the exact root and
                # report held cleanup, never abort the owner revocation or
                # acknowledge a native lease release.
                self._cleanup_pending=True

    def retry_cleanup(self):
        # Future owner loop only, no new admission or worker. Retry the same
        # retained object after an actual terminal worker, not a new path.
        if self._worker is not None or self.policy.phase=="awake":
            return False
        self._fence_root()
        return self._root is None and not self._cleanup_pending

    def stop(self,reason):
        action=self.policy.stop(reason)
        self._fence_root()
        return action

    def authority_tick(self,lifecycle):
        action=self.policy.authority_tick(self.now(),lifecycle,self.resolve,self.scope_current)
        if action!="unchanged":self._fence_root()
        return action

    def preparing_sleep(self,lifecycle):
        action=self.policy.preparing_sleep(lifecycle)
        self._fence_root()
        return action

    def poll_terminal(self,lifecycle):
        worker=self._worker
        if worker is None:return False
        # Event alone is not the terminal receipt. Actual completed thread
        # and join are both required; never infer stop from elapsed time.
        if not worker.terminal.is_set() or worker.thread.is_alive():
            return False
        worker.thread.join(timeout=0)
        if worker.thread.is_alive():return False
        self._worker=None
        if self.policy.phase=="awake" and not worker.cancel.is_set() and len(worker.result)==1:
            if self.policy.metadata_finished(worker.token,self.now(),lifecycle,self.resolve,self.scope_current):
                # A possible change remains visible until the owner stops
                # or explicitly reviews scope; a later stat cannot erase it.
                self._changed=self._changed or worker.result[0]!=self._baseline
                return True
        # On error, sleep, revoke or changed scope never publish a late result.
        if self.policy.phase=="awake":self.policy.stop("metadata_unavailable")
        self.policy.worker_stopped(worker.token)
        self._fence_root()
        return False

    def inhibitor_releasable(self,lifecycle):
        return (self._worker is None and self._root is None and not self._cleanup_pending
                and self.policy.inhibitor_releasable(lifecycle))

    def inhibitor_released(self,lifecycle):
        # Only the verified native adapter may call after closing exact FD.
        return self.inhibitor_releasable(lifecycle) and self.policy.inhibitor_released(lifecycle)

    def resume(self,lifecycle):
        if self._worker is not None:
            self.stop("untrusted_resume")
            return False
        self._fence_root()
        return self.policy.resume(lifecycle)

    def status(self):
        # No raw path, content, grant ID, internal descriptor or stamp.
        return {**self.policy.status(),"selected_metadata_changed":self._changed,
                "metadata_cleanup_pending":self._cleanup_pending}
