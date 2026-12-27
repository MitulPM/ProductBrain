import unittest
from engine.python.owner_metadata_lifecycle import OwnerMetadataLifecycle
from engine.python.selected_file_watch import WatchGrant


class OwnerLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.policy=OwnerMetadataLifecycle()
        self.grant=WatchGrant("work","product","authority",1,"a"*64,"b"*64,500)
        self.current=self.grant
        self.native=object()
        self.fs=True
        self.resolve=lambda:self.current
        self.filesystem=lambda grant:self.fs and grant==self.grant

    def activate(self):
        self.assertTrue(self.policy.enable(self.grant,self.native,0,self.resolve,self.filesystem))

    def prepare(self, at=60):
        return self.policy.prepare(at,self.native,self.resolve,self.filesystem)

    def finish(self, check, at=60):
        return self.policy.metadata_finished(check,at,self.native,self.resolve,self.filesystem)

    def test_default_off_and_exact_deadlines(self):
        self.assertIsNone(self.prepare())
        self.activate()
        self.assertIsNone(self.prepare(59))
        token=self.prepare()
        self.assertTrue(self.policy.before_metadata(token,60,self.native,self.resolve,self.filesystem))
        self.assertTrue(self.finish(token))
        self.assertEqual(self.policy.status()["last"],60)
        self.assertEqual(self.policy.status()["next"],120)
        self.assertIsNone(self.prepare(119))
        self.assertFalse(self.finish(token,120))

    def test_pre_sleep_fences_then_requires_terminal_worker(self):
        self.activate()
        token=self.prepare()
        self.assertEqual(self.policy.preparing_sleep(self.native),"cancel_and_wait")
        self.assertIsNone(self.prepare(300))
        self.assertFalse(self.finish(token,300))
        self.assertFalse(self.policy.inhibitor_releasable(self.native))
        self.assertFalse(self.policy.worker_stopped(object()))
        self.assertTrue(self.policy.worker_stopped(token))
        self.assertTrue(self.policy.inhibitor_releasable(self.native))
        self.assertTrue(self.policy.inhibitor_released(self.native))
        self.assertTrue(self.policy.resume(self.native))
        self.assertIsNone(self.prepare(300))
        self.assertFalse(self.policy.enable(self.grant,self.native,300,self.resolve,self.filesystem))
        self.assertTrue(self.policy.review_again())
        self.assertTrue(self.policy.enable(self.grant,object(),300,self.resolve,self.filesystem))
        self.assertEqual(self.policy.status()["next"],360)

    def test_authority_or_fs_loss_rejects_old_check(self):
        for lost in ("grant","filesystem","expiry","native"):
            with self.subTest(lost=lost):
                self.setUp()
                self.activate();token=self.prepare()
                when,native=60,self.native
                if lost=="grant": self.current=None
                elif lost=="filesystem": self.fs=False
                elif lost=="expiry": when=500
                else: native=object()
                self.assertFalse(self.policy.before_metadata(token,when,native,self.resolve,self.filesystem))
                self.assertEqual(self.policy.status()["phase"],"off")
                self.assertTrue(self.policy.status()["worker_stop_pending"])
                self.assertFalse(self.finish(token))
                self.assertTrue(self.policy.worker_stopped(token))
                self.assertTrue(self.policy.inhibitor_releasable(self.native))
                self.assertFalse(self.policy.inhibitor_released(object()))
                self.assertTrue(self.policy.inhibitor_released(self.native))

    def test_hide_close_quit_and_fake_wake(self):
        self.activate()
        self.assertEqual(self.policy.set_window("hide"),"unchanged")
        self.assertIsNotNone(self.prepare())
        self.assertEqual(self.policy.set_window("close"),"cancel_and_wait")
        self.assertIsNone(self.prepare())
        self.setUp();self.activate()
        self.assertFalse(self.policy.resume(self.native))
        self.assertIsNone(self.prepare())
        self.policy.set_window("quit")
        self.assertFalse(self.policy.enable(self.grant,self.native,0,self.resolve,self.filesystem))

    def test_no_due_at_or_after_expiry_but_expiry_still_fences(self):
        from dataclasses import replace
        for expiry in (30,60):
            self.setUp()
            self.grant=replace(self.grant,expires_at=expiry)
            self.current=self.grant
            self.activate()
            self.assertIsNone(self.policy.status()["next"])
            self.assertIsNone(self.prepare(expiry-1))
            self.assertIsNone(self.prepare(expiry))
            self.assertEqual(self.policy.status()["phase"],"off")
        self.setUp()
        self.grant=replace(self.grant,expires_at=120);self.current=self.grant
        self.activate()
        token=self.prepare(60)
        self.assertTrue(self.finish(token,60))
        self.assertIsNone(self.policy.status()["next"])
        self.assertIsNone(self.prepare(120))
        self.assertEqual(self.policy.status()["phase"],"off")

    def test_expiry_timer_fences_active_worker_independently(self):
        from dataclasses import replace
        self.grant=replace(self.grant,expires_at=61)
        self.current=self.grant
        self.activate()
        token=self.prepare(60)
        self.assertIsNotNone(token)
        self.assertEqual(self.policy.authority_deadline(),61)
        self.assertEqual(self.policy.authority_tick(60,self.native,self.resolve,self.filesystem),"unchanged")
        self.assertEqual(self.policy.authority_tick(61,self.native,self.resolve,self.filesystem),"cancel_and_wait")
        self.assertIsNone(self.policy.authority_deadline())
        self.assertFalse(self.finish(token,61))
        self.assertFalse(self.policy.inhibitor_releasable(self.native))
        self.assertTrue(self.policy.worker_stopped(token))
        self.assertTrue(self.policy.inhibitor_releasable(self.native))

    def test_expiry_timer_fences_when_no_observation_can_be_scheduled(self):
        from dataclasses import replace
        self.grant=replace(self.grant,expires_at=60)
        self.current=self.grant
        self.activate()
        self.assertIsNone(self.policy.status()["next"])
        self.assertEqual(self.policy.authority_deadline(),60)
        self.assertEqual(self.policy.authority_tick(60,self.native,self.resolve,self.filesystem),"quiescent")
        self.assertIsNone(self.policy.authority_deadline())
        self.assertTrue(self.policy.inhibitor_releasable(self.native))

    def test_distinguish_hidden_closed_quit_and_local_link_without_egress(self):
        self.activate()
        self.policy.observe_local_link("no_active_link")
        self.assertEqual(self.policy.status()["local_link"],"no_active_link")
        self.assertEqual(self.policy.status()["scope"],"selected_local_source")
        self.assertEqual(self.policy.set_window("hide"),"unchanged")
        self.assertEqual(self.policy.status()["window"],"hidden")
        self.assertIsNone(self.policy.status()["termination"])
        self.assertEqual(self.policy.set_window("close"),"quiescent")
        self.assertEqual(self.policy.status()["termination"],"close")
        self.assertEqual(self.policy.status()["scope"],"none")
        self.policy.set_window("show")
        self.assertEqual(self.policy.status()["window"],"closed")
        self.assertFalse(self.policy.enable(self.grant,self.native,0,self.resolve,self.filesystem))
        self.policy.set_window("quit")
        self.assertEqual(self.policy.status()["termination"],"quit")
        self.policy.observe_local_link("internet_confirmed")
        self.assertEqual(self.policy.status()["local_link"],"unknown")
