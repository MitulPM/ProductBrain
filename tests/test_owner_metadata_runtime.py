from threading import Event
import time
import unittest
from engine.python.owner_metadata_lifecycle import OwnerMetadataLifecycle
from engine.python.owner_metadata_runtime import OwnerMetadataRuntime
from engine.python.selected_file_watch import WatchGrant


class Root:
    def __init__(self,stamp=None):
        self.stamp=stamp;self.entered=Event();self.release=Event()
        self.invalid=False;self.closed=False;self.calls=0
    def metadata(self):
        self.calls+=1;self.entered.set()
        if not self.release.wait(2):raise RuntimeError("bounded test held")
        if self.invalid:raise ValueError("invalidated")
        return self.stamp
    def invalidate(self):self.invalid=True
    def close(self):self.invalid=True;self.closed=True


class TestOwnerMetadataRuntime(unittest.TestCase):
    def setUp(self):
        self.policy=OwnerMetadataLifecycle()
        self.now=0;self.grant=WatchGrant("work","product","authority",1,"a"*64,"b"*64,500)
        self.current=self.grant;self.native=object()
        self.runtime=OwnerMetadataRuntime(self.policy,lambda:self.now,lambda:self.current,lambda _:True)
        self.root=Root("changed")
        self.assertTrue(self.runtime.admit(self.root,"baseline",self.grant,self.native))
        self.addCleanup(self.cleanup_worker)

    def cleanup_worker(self):
        self.root.release.set()
        if self.runtime._worker is not None:
            self.runtime._worker.thread.join(2)
            self.runtime.poll_terminal(self.native)
        self.runtime.stop("quit")

    def dispatch(self):
        self.now=60;self.assertTrue(self.runtime.dispatch(self.native))
        self.assertTrue(self.root.entered.wait(1))

    def terminal(self):
        self.root.release.set()
        worker=self.runtime._worker
        worker.thread.join(1)
        self.assertFalse(worker.thread.is_alive())
        return self.runtime.poll_terminal(self.native)

    def test_only_terminal_metadata_can_publish_change(self):
        self.dispatch()
        self.assertFalse(self.runtime.poll_terminal(self.native))
        self.assertFalse(self.runtime.status()["selected_metadata_changed"])
        self.assertTrue(self.terminal())
        self.assertTrue(self.runtime.status()["selected_metadata_changed"])
        self.assertEqual(self.runtime.status()["last"],60)
        self.assertEqual(self.root.calls,1)

    def test_prepare_sleep_invalidates_without_pretending_worker_stopped(self):
        self.dispatch()
        self.assertEqual(self.runtime.preparing_sleep(self.native),"cancel_and_wait")
        self.assertTrue(self.root.invalid);self.assertFalse(self.root.closed)
        self.assertFalse(self.runtime.inhibitor_releasable(self.native))
        self.assertFalse(self.runtime.inhibitor_released(self.native))
        self.assertFalse(self.runtime.poll_terminal(self.native))
        self.assertFalse(self.terminal())
        self.assertTrue(self.root.closed)
        self.assertTrue(self.runtime.inhibitor_releasable(self.native))
        self.assertTrue(self.runtime.inhibitor_released(self.native))
        self.assertTrue(self.runtime.resume(self.native))
        self.assertEqual(self.runtime.status()["phase"],"resume_review_required")
        self.assertFalse(self.runtime.dispatch(self.native))
        self.assertFalse(self.runtime.status()["selected_metadata_changed"])

    def test_revoked_active_worker_cannot_publish(self):
        self.dispatch();self.current=None
        self.assertEqual(self.runtime.authority_tick(self.native),"cancel_and_wait")
        self.assertFalse(self.runtime.inhibitor_releasable(self.native))
        self.assertFalse(self.terminal())
        self.assertTrue(self.root.closed);self.assertTrue(self.runtime.inhibitor_releasable(self.native))
        self.assertFalse(self.runtime.status()["selected_metadata_changed"])

    def test_quit_fences_and_no_next(self):
        self.dispatch()
        self.assertEqual(self.runtime.stop("quit"),"cancel_and_wait")
        self.assertFalse(self.runtime.status()["next"])
        self.assertFalse(self.terminal())
        self.assertTrue(self.root.closed)
        self.assertFalse(self.runtime.dispatch(self.native))

    def test_failed_root_close_does_not_abort_revocation_or_ack_release(self):
        from unittest.mock import patch
        with patch.object(self.root,"close",side_effect=OSError("synthetic close error")):
            self.assertEqual(self.runtime.stop("revoked"),"quiescent")
            self.assertEqual(self.runtime.status()["phase"],"off")
            self.assertTrue(self.root.invalid)
            self.assertTrue(self.runtime.status()["metadata_cleanup_pending"])
            self.assertFalse(self.runtime.inhibitor_releasable(self.native))
            self.assertFalse(self.runtime.inhibitor_released(self.native))
        self.assertTrue(self.runtime.retry_cleanup())
        self.assertTrue(self.root.closed)
        self.assertTrue(self.runtime.inhibitor_releasable(self.native))

    def test_unstarted_thread_has_no_worker_but_no_success(self):
        from unittest.mock import patch
        self.now=60
        with patch("engine.python.owner_metadata_runtime.Thread.start",side_effect=RuntimeError("synthetic thread limit")):
            self.assertFalse(self.runtime.dispatch(self.native))
        self.assertIsNone(self.runtime._worker)
        self.assertEqual(self.root.calls,0)
        self.assertTrue(self.root.closed)
        self.assertFalse(self.runtime.status()["selected_metadata_changed"])
        self.assertTrue(self.runtime.inhibitor_releasable(self.native))
