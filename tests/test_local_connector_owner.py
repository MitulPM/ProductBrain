"""Ordinary owner's exact retained local connector, no background or external service."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sqlite3
from engine.python.discovery_api import Discovery
from engine.python.draft_api import action
from engine.python.evidence_store import EvidenceStore


class LocalConnector(TestCase):
    def test_queued_revoke_no_fetch_and_unrelated_save(self):
        with TemporaryDirectory() as temp:
            base=Path(temp);workspace=base/"workspace";workspace.mkdir()
            selected=base/"selected";selected.mkdir()
            source=selected/"policy.md";original=b"Guest comments.\r\nNo extra seat.\r\n"
            source.write_bytes(original)
            initial=action(workspace,"read_draft",None)["record"]
            owner=Discovery(workspace)
            self.assertEqual(owner("authorize_local_connector",{"selection":"f"*32,"choice":"authorize_one_local_source"}),{"state":"unavailable"})
            def select():
                folder=owner("discover_preview",{"path":str(selected)})["selection"]
                token=owner("discover_step",{"selection":folder})["files"][0]["staged"]
                request={"selection":folder,"staged":token}
                owner("inspect_staged_source",{**request,"start_line":None,"end_line":None})
                retained=owner("retain_staged_source",{**request,"choice":"keep_as_evidence"})["reference"]
                view=owner("read_local_connector",{})
                self.assertEqual(view["state"],"eligible")
                self.assertEqual(view["source"],"policy.md")
                return retained,{"selection":view["selection"]}
            retained,key=select()
            self.assertEqual(owner("authorize_local_connector",{**key,"choice":"authorize_one_local_source","path":str(source)}),{"state":"unavailable"})
            self.assertEqual(owner("authorize_local_connector",{**key,"choice":"authorize_one_local_source"})["state"],"active")
            self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
            # Positive control: actual post-authorize selected-file read, unchanged evidence.
            self.assertEqual(owner("run_local_connector",key)["fetch_attempts"],1)
            self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
            watch=owner._watch;before=watch.fetch_attempts
            source.write_bytes(b"Changed source after queue.\r\n")
            stored=(workspace/"evidence-v1.sqlite3").read_bytes()
            with patch.object(watch,"_read",side_effect=AssertionError("Revoked read attempted")) as read:
                revoked=owner("revoke_local_connector",key)
                self.assertEqual((revoked["state"],revoked["fetch_attempts"],revoked["health"]),("revoked",before,"not_current"))
                self.assertNotIn("selection",revoked)
                self.assertEqual(owner("run_local_connector",key),revoked)
                self.assertEqual(owner("run_local_connector",key),revoked)
                read.assert_not_called()
                self.assertEqual(watch.fetch_attempts,before)
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),stored)
            body=initial["body"];body["title"]="Unrelated local decision"
            saved=action(workspace,"save_draft",{"revision":initial["revision"],"body":body})
            self.assertEqual(saved["state"],"saved")
            self.assertEqual(action(workspace,"read_draft",None)["record"]["body"],body)
            with closing(sqlite3.connect(workspace/"evidence-v1.sqlite3")) as db:
                self.assertEqual(EvidenceStore(db).passage(initial["product"],retained)["raw"],original)
            self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
            self.assertEqual(owner("authorize_local_connector",{**key,"choice":"authorize_one_local_source"}),{"state":"unavailable"})
            self.assertEqual(Discovery(workspace)("read_local_connector",{})["state"],"unselected")
            newer,newkey=select()
            self.assertNotEqual(newer,retained);self.assertNotEqual(newkey,key)
            self.assertEqual(owner("authorize_local_connector",{**newkey,"choice":"authorize_one_local_source"})["state"],"active")


    def test_short_authorization_status_expiry_fences_old_queue_without_read(self):
        from datetime import datetime
        from engine.python.discovery_api import grant_clock
        with TemporaryDirectory() as temp:
            base=Path(temp);workspace=base/"workspace";workspace.mkdir()
            selected=base/"selected";selected.mkdir();source=selected/"policy.md"
            source.write_bytes(b"Original local evidence.\r\n")
            action(workspace,"read_draft",None)
            owner=Discovery(workspace)
            folder=owner("discover_preview",{"path":str(selected)})["selection"]
            staged=owner("discover_step",{"selection":folder})["files"][0]["staged"]
            request={"selection":folder,"staged":staged}
            owner("inspect_staged_source",{**request,"start_line":None,"end_line":None})
            owner("retain_staged_source",{**request,"choice":"keep_as_evidence"})
            key={"selection":owner("read_local_connector",{})["selection"]}
            grant={**key,"choice":"authorize_one_local_source","duration_seconds":60}
            for invalid in (0,59,601,True,"60"):
                self.assertEqual(owner("authorize_local_connector",{**grant,"duration_seconds":invalid}),{"state":"unavailable"})
            active=owner("authorize_local_connector",grant)
            self.assertEqual((active["state"],active["health"]),("active","checked_local"))
            self.assertGreater(active["remaining_ms"],0);self.assertLessEqual(active["remaining_ms"],60000)
            expiry=datetime.fromisoformat(active["expires_at_utc"]);probe=datetime.fromisoformat(active["last_success_utc"])
            self.assertGreaterEqual((expiry-probe).total_seconds(),59)
            self.assertLessEqual((expiry-probe).total_seconds(),60)
            queued=owner("queue_local_connector",key)
            self.assertEqual(queued["state"],"queued")
            watch=owner._watch
            with patch.object(watch,"_read",side_effect=AssertionError("Expired read attempted")) as read:
                self.assertEqual(owner("read_local_connector",{})["fetch_attempts"],0)
                # This is a source-level boundary/clock challenge. The actual
                # installed native witness waits a real owner-authorized minute.
                with patch("engine.python.discovery_api.grant_clock",return_value=grant_clock()+61):
                    expired=owner("read_local_connector",{})
                    self.assertEqual((expired["state"],expired["health"]),("expired","not_current"))
                    self.assertEqual(expired["last_success_utc"],active["last_success_utc"])
                    self.assertNotIn("selection",expired);self.assertNotIn("remaining_ms",expired)
                    self.assertEqual(owner("run_local_connector",key),expired)
                    self.assertEqual(owner("queue_local_connector",key),{"state":"unavailable"})
                    self.assertEqual(owner("authorize_local_connector",grant),{"state":"unavailable"})
                read.assert_not_called()
            self.assertEqual(Discovery(workspace)("read_local_connector",{})["health"],"not_current")


import os
from unittest import skipUnless


@skipUnless(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE"),"Exact installed owner only")
class InstalledLocalConnector(TestCase):
    def test_packaged_owner_no_actual_open_after_revoke(self):
        from test_approval_owner_ipc import owner
        from engine.python.workspace_ipc import LocalPeerError
        from base64 import b64decode
        import ctypes
        with TemporaryDirectory(prefix="pb-local-") as temp:
            base=Path(temp); workspace=base/"workspace"; workspace.mkdir(mode=0o700)
            runtime=base/"run";runtime.mkdir(mode=0o700)
            selected=base/"selected";selected.mkdir(mode=0o700)
            source=selected/"policy.md";original=b"Guest comments.\r\nNo extra seat.\r\n"
            source.write_bytes(original);source.chmod(0o600)
            with owner(workspace,runtime) as send:
                initial=send("read_draft",None)["record"]
                # Authorized disposable owner IPC models the exact native-picker selection.
                # This proves installed backend authority; not keyboard picker acceptance.
                folder=send("discover_preview",{"path":str(selected)})["selection"]
                token=send("discover_step",{"selection":folder})["files"][0]["staged"]
                request={"selection":folder,"staged":token}
                send("inspect_staged_source",{**request,"start_line":None,"end_line":None})
                retained=send("retain_staged_source",{**request,"choice":"keep_as_evidence"})["reference"]
                status=send("read_local_connector",{});self.assertEqual(status["state"],"eligible")
                key={"selection":status["selection"]}
                grant={**key,"choice":"authorize_one_local_source"}
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("authorize_local_connector",grant,authenticated=False)
                self.assertEqual(send("authorize_local_connector",grant)["state"],"active")
                # Kernel IN_OPEN/IN_ACCESS only for the exact disposable source;
                # no payload capture. Drain all test-driver writes before denial.
                libc=ctypes.CDLL(None,use_errno=True)
                fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
                self.assertGreaterEqual(fd,0)
                def drain():
                    size=0
                    while True:
                        try:size+=len(os.read(fd,64*1024))
                        except BlockingIOError:return size
                try:
                    self.assertGreaterEqual(libc.inotify_add_watch(fd,os.fsencode(source),0x20|0x1),0)
                    self.assertEqual(send("queue_local_connector",key)["state"],"queued")
                    self.assertEqual(send("run_local_connector",key)["fetch_attempts"],1)
                    self.assertGreater(drain(),0,"Positive read must actually open the selected file.")
                    self.assertEqual(send("queue_local_connector",key)["state"],"queued")
                    source.write_bytes(b"Changed after queue.\r\n");drain()
                    before=(workspace/"evidence-v1.sqlite3").read_bytes()
                    revoked=send("revoke_local_connector",key)
                    self.assertEqual((revoked["state"],revoked["fetch_attempts"],revoked["health"]),("revoked",1,"not_current"))
                    self.assertNotIn("selection",revoked)
                    for _ in range(2):self.assertEqual(send("run_local_connector",key),revoked)
                    self.assertEqual(drain(),0,"Revoked queued file was actually opened/read.")
                    self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),before)
                    body=initial["body"];body["title"]="Unrelated local save"
                    saved=send("save_draft",{"revision":initial["revision"],"body":body})
                    self.assertEqual(saved["state"],"saved")
                    self.assertEqual(drain(),0,"Unrelated save opened the revoked source.")
                finally:os.close(fd)
                passage=send("read_evidence",{"reference":retained,"start_line":None,"end_line":None})["passage"]
                self.assertEqual(b64decode(passage["bytes"]),original)
            with owner(workspace,runtime) as send:
                self.assertEqual(send("read_draft",None)["record"]["body"]["title"],"Unrelated local save")
                self.assertEqual(send("read_local_connector",{})["state"],"unselected")
                self.assertEqual(send("run_local_connector",key),{"state":"unavailable"})
            self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
            print("PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_REVOKE_OWNER_PASS",flush=True)


    def test_packaged_owner_real_expiry_denies_old_tick_and_restart(self):
        from test_approval_owner_ipc import owner
        from base64 import b64decode
        import ctypes,time
        with TemporaryDirectory(prefix="pb-expiry-") as temp:
            base=Path(temp);workspace=base/"workspace";workspace.mkdir(mode=0o700)
            runtime=base/"run";runtime.mkdir(mode=0o700)
            selected=base/"selected";selected.mkdir(mode=0o700)
            source=selected/"policy.md";original=b"Original local source.\r\n"
            source.write_bytes(original);source.chmod(0o600)
            with owner(workspace,runtime) as send:
                initial=send("read_draft",None)["record"]
                folder=send("discover_preview",{"path":str(selected)})["selection"]
                token=send("discover_step",{"selection":folder})["files"][0]["staged"]
                request={"selection":folder,"staged":token}
                send("inspect_staged_source",{**request,"start_line":None,"end_line":None})
                retained=send("retain_staged_source",{**request,"choice":"keep_as_evidence"})["reference"]
                key={"selection":send("read_local_connector",{})["selection"]}
                grant={**key,"choice":"authorize_one_local_source","duration_seconds":60}
                libc=ctypes.CDLL(None,use_errno=True)
                fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
                self.assertGreaterEqual(fd,0)
                def drain():
                    size=0
                    while True:
                        try:size+=len(os.read(fd,64*1024))
                        except BlockingIOError:return size
                try:
                    self.assertGreaterEqual(libc.inotify_add_watch(fd,os.fsencode(source),0x20|0x1),0)
                    active=send("authorize_local_connector",grant)
                    self.assertEqual((active["state"],active["health"]),("active","checked_local"))
                    self.assertGreater(drain(),0)
                    self.assertGreater(active["remaining_ms"],0);self.assertLessEqual(active["remaining_ms"],60000)
                    self.assertEqual(send("queue_local_connector",key)["state"],"queued")
                    self.assertEqual(send("run_local_connector",key)["fetch_attempts"],1)
                    self.assertGreater(drain(),0)
                    queued=send("queue_local_connector",key)
                    self.assertEqual(queued["state"],"queued")
                    self.assertEqual(drain(),0)
                    before=(workspace/"evidence-v1.sqlite3").read_bytes()
                    source.write_bytes(b"Changed after queue.\r\n");drain()
                    # The real installed grant expires with monotonic time.
                    # No time hook or fixture override; wait past its reported remaining bound.
                    time.sleep(queued["remaining_ms"]/1000+1.0)
                    expired=send("read_local_connector",{})
                    self.assertEqual((expired["state"],expired["health"],expired["fetch_attempts"]),("expired","not_current",1))
                    self.assertNotIn("selection",expired);self.assertNotIn("remaining_ms",expired)
                    self.assertEqual(expired["expires_at_utc"],active["expires_at_utc"])
                    self.assertEqual(expired["last_success_utc"],queued["last_success_utc"])
                    self.assertEqual(send("run_local_connector",key),expired)
                    self.assertEqual(send("queue_local_connector",key),{"state":"unavailable"})
                    self.assertEqual(send("authorize_local_connector",grant),{"state":"unavailable"})
                    self.assertEqual(drain(),0,"Expired queued source was actually reopened.")
                    body=initial["body"];body["title"]="Unrelated after expiry"
                    self.assertEqual(send("save_draft",{"revision":initial["revision"],"body":body})["state"],"saved")
                    self.assertEqual(drain(),0)
                    self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),before)
                finally:os.close(fd)
                passage=send("read_evidence",{"reference":retained,"start_line":None,"end_line":None})["passage"]
                self.assertEqual(b64decode(passage["bytes"]),original)
            with owner(workspace,runtime) as send:
                self.assertEqual(send("read_draft",None)["record"]["body"]["title"],"Unrelated after expiry")
                self.assertEqual(send("read_local_connector",{})["state"],"unselected")
                self.assertEqual(send("read_local_connector",{})["health"],"not_current")
                self.assertEqual(send("run_local_connector",key),{"state":"unavailable"})
                self.assertEqual(send("authorize_local_connector",grant),{"state":"unavailable"})
            print("PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_EXPIRY_OWNER_PASS",flush=True)


@skipUnless(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE"),"Exact installed ordinary owner only")
class InstalledOwnerTerminal(TestCase):
    def test_actual_ordinary_owner_eof_releases_queued_grant_no_evidence_change(self):
        from test_owner_terminal_monitor import select
        from test_approval_owner_ipc import owner
        with TemporaryDirectory(prefix='pbmt-') as temp:
            root=Path(temp);workspace=root/'work';runtime=root/'run';selected=root/'source'
            for path in (workspace,runtime,selected):path.mkdir(mode=0o700)
            original=b'Original selected source\n';source=selected/'report.md';source.write_bytes(original)
            def files():return {p.name:p.read_bytes() for p in workspace.glob('*.sqlite3')}
            with owner(workspace,runtime,require_clean_exit=True) as send:
                send('read_draft',None);retained,key=select(send,selected)
                before=files();source.write_bytes(b'Unreviewed edit after queue\n')
                self.assertEqual(send('read_local_connector',{})['fetch_attempts'],0)
            self.assertFalse((workspace/'.productbrain.owner.json').exists());self.assertEqual(list(runtime.iterdir()),[])
            self.assertEqual(files(),before)
            with owner(workspace,runtime,require_clean_exit=True) as send:
                self.assertEqual(send('read_local_connector',{})['state'],'unselected')
                self.assertEqual(send('run_local_connector',key),{'state':'unavailable'})
                result=send('read_evidence',{'reference':retained,'start_line':None,'end_line':None})
                self.assertEqual(result['state'],'passage')
                import base64
                self.assertEqual(base64.b64decode(result['passage']['bytes']),original)
            self.assertEqual(files(),before)
