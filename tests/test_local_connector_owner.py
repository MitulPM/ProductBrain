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
                self.assertEqual(revoked,{"state":"revoked","fetch_attempts":before})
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
                    self.assertEqual(revoked,{"state":"revoked","fetch_attempts":1})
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
