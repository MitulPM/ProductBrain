import json
import unittest
from engine.python.owner_metadata_events import Held,canonical
from test_owner_metadata_runtime import Root
from engine.python.owner_metadata_lifecycle import OwnerMetadataLifecycle
from engine.python.owner_metadata_runtime import OwnerMetadataRuntime
from engine.python.selected_file_watch import WatchGrant

class NativeEventTests(unittest.TestCase):
    def setUp(self):
        self.policy=OwnerMetadataLifecycle();self.now=0
        self.grant=WatchGrant('work','product','authority',1,'a'*64,'b'*64,500)
        self.current=self.grant;self.native=object();self.root=Root('changed')
        self.runtime=OwnerMetadataRuntime(self.policy,lambda:self.now,lambda:self.current,lambda _:True,owner_binding=('a:b','c'*32))
        self.assertTrue(self.runtime.admit(self.root,'baseline',self.grant,self.native))
        self.addCleanup(self.cleanup_worker)
    def cleanup_worker(self):
        self.root.release.set()
        if self.runtime._worker is not None:
            self.runtime._worker.thread.join(2);self.runtime.poll_terminal(self.native)
        self.runtime.stop('quit')
    def dispatch(self):
        self.now=60;self.assertTrue(self.runtime.dispatch(self.native));self.assertTrue(self.root.entered.wait(1))
    def bind(self):
        self.binding={'version':1,'workspace':'a:b','incarnation':'c'*32,'lease':'d'*32,'epoch':7}
        return self.runtime.bind_native_events(self.native,'a:b','c'*32,'d'*32,7)
    def frame(self,event,sequence,nonce,previous=None):return canonical({**self.binding,'sequence':sequence,'event':event,'nonce':nonce*32,'previous':previous})
    def test_actual_worker_pending_then_terminal_ack_then_release_resume(self):
        bridge=self.bind();self.dispatch();sleep=self.frame('prepare_sleep',1,'a')
        self.assertEqual(json.loads(bridge.event(sleep))['state'],'pending')
        self.assertTrue(self.root.invalid);self.assertFalse(self.root.closed)
        self.assertEqual(json.loads(bridge.event(sleep))['state'],'pending')
        self.root.release.set();self.runtime._worker.thread.join(1)
        ack=bridge.event(sleep);self.assertEqual(json.loads(ack)['state'],'quiescent');self.assertEqual(bridge.event(sleep),ack)
        self.assertTrue(self.root.closed);self.assertTrue(self.runtime.inhibitor_releasable(self.native))
        released=self.frame('release_confirmed',2,'b','a'*32)
        self.assertEqual(json.loads(bridge.event(released))['state'],'release_recorded')
        self.assertEqual(json.loads(bridge.event(self.frame('resume',3,'e','b'*32)))['state'],'review_required')
        self.assertFalse(self.runtime.dispatch(self.native));self.assertEqual(self.runtime.status()['phase'],'resume_review_required')
    def test_early_release_wrong_session_and_no_duplicate_channel(self):
        bridge=self.bind();self.dispatch();sleep=self.frame('prepare_sleep',1,'a');bridge.event(sleep)
        with self.assertRaises(ValueError):self.runtime.bind_native_events(self.native,'a:b','c'*32,'d'*32,7)
        with self.assertRaises(Held):bridge.event(self.frame('release_confirmed',2,'b','a'*32))
        self.root.release.set();self.runtime._worker.thread.join(1);self.runtime.poll_terminal(self.native)
        self.assertFalse(self.runtime.dispatch(self.native))
        with self.assertRaises(Held):bridge.event(sleep)
        self.assertTrue(self.runtime.inhibitor_releasable(self.native)) # held native release, no receipt
    def test_native_binding_cannot_be_substituted(self):
        with self.assertRaises(ValueError):self.runtime.bind_native_events(self.native,'a:c','c'*32,'d'*32,7)
        with self.assertRaises(ValueError):self.runtime.bind_native_events(object(),'a:b','c'*32,'d'*32,7)
        self.assertIsNotNone(self.bind())
    def test_malformed_binding_fences_no_ack(self):
        bridge=self.bind();self.dispatch();raw=self.frame('stop',1,'a').replace(b'"workspace":"a:b"',b'"workspace":"a:c"')
        with self.assertRaises(Held):bridge.event(raw)
        self.assertTrue(self.root.invalid);self.assertFalse(self.runtime.status()['selected_metadata_changed'])

class ActualLocalScopeEventTests(unittest.TestCase):
    def test_existing_owner_selected_root_terminal_not_late_publish(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import os
        from engine.python.discovery_api import Discovery,grant_clock
        from engine.python.draft_api import action
        from engine.python import local_metadata_boundary as boundary
        # Actual hosted /tmp is disk-backed, not the independently qualified
        # tmpfs metadata boundary. Select a real already-mounted, visible
        # writable tmpfs without mounting anything or weakening admission.
        parent=None
        for candidate in ('/dev/shm','/tmp'):
            fd=None
            try:
                fd=os.open(candidate,os.O_PATH|os.O_DIRECTORY|os.O_CLOEXEC|os.O_NOFOLLOW)
                if boundary._filesystem(fd)==boundary._TMPFS:
                    boundary._current_mount(candidate,boundary._mount_id(fd),os.fstat(fd).st_dev,fd)
                    if os.access(candidate,os.W_OK|os.X_OK):parent=candidate;break
            except (OSError,boundary.MetadataUnavailable):pass
            finally:
                if fd is not None:os.close(fd)
        if parent is None:
            if os.environ.get('GITHUB_ACTIONS')=='true':self.fail('Actual hosted tmpfs metadata scope unavailable')
            self.skipTest('No already mounted exact supported writable tmpfs')
        with TemporaryDirectory() as tmp,TemporaryDirectory(prefix='pb-meta-',dir=parent) as chosen:
            root=Path(tmp);workspace=root/'work';workspace.mkdir();selected=Path(chosen)
            source=selected/'report.md';source.write_bytes(b'Original retained evidence\n');action(workspace,'read_draft',None)
            info=workspace.stat();actual_workspace=f"{info.st_dev:x}:{info.st_ino:x}"
            discovery=Discovery(workspace,owner_binding=(actual_workspace,'c'*32));self.addCleanup(discovery.close_session)
            folder=discovery('discover_preview',{'path':str(selected)})['selection']
            staged=discovery('discover_step',{'selection':folder})['files'][0]['staged']
            req={'selection':folder,'staged':staged};discovery('inspect_staged_source',{**req,'start_line':None,'end_line':None})
            discovery('retain_staged_source',{**req,'choice':'keep_as_evidence'})
            key={'selection':discovery('read_local_connector',{})['selection']}
            self.assertEqual(discovery('authorize_local_connector',{**key,'choice':'watch_one_local_source'})['state'],'active')
            watch=discovery._watch;borrow=watch.borrow_metadata_root();baseline=borrow.metadata()
            prior=(workspace/'evidence-v1.sqlite3').read_bytes();runtime=discovery._metadata_runtime
            native=object();now=grant_clock();runtime.now=lambda:now
            self.assertTrue(runtime.admit(borrow,baseline,discovery._grant,native))
            bridge=runtime.bind_native_events(native,actual_workspace,'c'*32,'d'*32,7)
            now+=60;source.write_bytes(b'Unreviewed changed bytes\n')
            self.assertTrue(runtime.dispatch(native));runtime._worker.thread.join(1)
            event={'version':1,'workspace':actual_workspace,'incarnation':'c'*32,'lease':'d'*32,'epoch':7,'sequence':1,'event':'prepare_sleep','nonce':'a'*32,'previous':None}
            self.assertEqual(json.loads(bridge.event(canonical(event)))['state'],'quiescent')
            self.assertFalse(runtime.status()['selected_metadata_changed']);self.assertEqual((workspace/'evidence-v1.sqlite3').read_bytes(),prior)
            released={**event,'sequence':2,'event':'release_confirmed','nonce':'b'*32,'previous':'a'*32}
            self.assertEqual(json.loads(bridge.event(canonical(released)))['state'],'release_recorded')
            self.assertTrue(discovery.close_session())
