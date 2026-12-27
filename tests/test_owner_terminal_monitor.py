"""No activation claim: actual ordinary local grant terminal cleanup."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from engine.python.discovery_api import Discovery
from engine.python.draft_api import action
from test_approval_owner_ipc import owner


def select(send,selected):
    folder=send('discover_preview',{'path':str(selected)})['selection']
    token=send('discover_step',{'selection':folder})['files'][0]['staged']
    request={'selection':folder,'staged':token}
    send('inspect_staged_source',{**request,'start_line':None,'end_line':None})
    retained=send('retain_staged_source',{**request,'choice':'keep_as_evidence'})['reference']
    status=send('read_local_connector',{});assert status['state']=='eligible'
    key={'selection':status['selection']}
    active=send('authorize_local_connector',{**key,'choice':'watch_one_local_source','duration_seconds':60})
    assert active['state']=='active' and active['mode']=='notifications'
    assert send('queue_local_connector',key)['state']=='queued'
    return retained,key


class MonitorTerminalTests(TestCase):
    def test_exact_notification_timer_joins_and_old_owner_stays_fenced(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);workspace=root/'workspace';workspace.mkdir();selected=root/'source';selected.mkdir()
            (selected/'report.md').write_bytes(b'Original selected source\n');action(workspace,'read_draft',None)
            discovery=Discovery(workspace);retained,key=select(discovery,selected)
            thread=discovery._watch._expiry_thread;watch=discovery._watch
            self.assertTrue(thread.is_alive());self.assertTrue(discovery.close_session())
            self.assertFalse(thread.is_alive());self.assertFalse(watch.active());self.assertEqual(watch.fetch_attempts,0)
            self.assertEqual(discovery('run_local_connector',key),{'state':'unavailable'})
            self.assertTrue(discovery.close_session())
    def test_observed_resume_cancels_queued_scope_before_metadata_or_content(self):
        from unittest.mock import patch
        with TemporaryDirectory() as temp:
            root=Path(temp);workspace=root/'workspace';workspace.mkdir();selected=root/'source';selected.mkdir()
            source=selected/'report.md';source.write_bytes(b'Original selected source\n');action(workspace,'read_draft',None)
            discovery=Discovery(workspace)
            with patch('engine.python.discovery_api.suspend_gap',return_value=1.0):
                retained,key=select(discovery,selected)
            watch=discovery._watch;before=(workspace/'evidence-v1.sqlite3').read_bytes()
            source.write_bytes(b'Unreviewed after resume\n')
            with patch('engine.python.discovery_api.suspend_gap',return_value=2.0),patch.object(watch,'_read',side_effect=AssertionError('resume read attempted')) as read:
                result=discovery('run_local_connector',key)
                self.assertEqual(result['state'],'resume_review_required');self.assertEqual(result['fetch_attempts'],0)
                self.assertNotIn('selection',result);self.assertEqual(discovery('read_local_connector',{}),result)
                read.assert_not_called()
            self.assertEqual((workspace/'evidence-v1.sqlite3').read_bytes(),before)
            self.assertTrue(discovery.close_session())
