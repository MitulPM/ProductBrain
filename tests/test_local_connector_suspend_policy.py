"""Suspend-elapsed clock challenge through ordinary retained-source owner API.

No host suspend, OS lifecycle event or installed-product acceptance claimed.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase, mock, skipUnless

from engine.python.discovery_api import Discovery
from engine.python.draft_api import action


class SuspendElapsedAuthority(TestCase):
    def select(self, root):
        workspace=root/"workspace";workspace.mkdir()
        selected=root/"selected";selected.mkdir()
        source=selected/"policy.md";source.write_bytes(b"Original policy.\n")
        record=action(workspace,"read_draft",None)["record"]
        owner=Discovery(workspace)
        selection=owner("discover_preview",{"path":str(selected)})["selection"]
        staged=owner("discover_step",{"selection":selection})["files"][0]["staged"]
        request={"selection":selection,"staged":staged}
        owner("inspect_staged_source",{**request,"start_line":None,"end_line":None})
        owner("retain_staged_source",{**request,"choice":"keep_as_evidence"})
        key={"selection":owner("read_local_connector",{})["selection"]}
        return owner,workspace,source,record,key

    @skipUnless(hasattr(time,"CLOCK_BOOTTIME"),"Linux suspend-inclusive clock required")
    def test_suspend_elapsed_expires_queued_source_before_metadata_or_content(self):
        with TemporaryDirectory() as temporary:
            owner,workspace,source,record,key=self.select(Path(temporary))
            try:
                now=[1000.0]
                real=time.clock_gettime
                # Preserve a plausible paired clock baseline: suspend moves
                # BOOTTIME only; MONOTONIC remains fixed in this challenge.
                mono=now[0]-10.0
                def elapsed(clock):
                    if clock==time.CLOCK_BOOTTIME:return now[0]
                    if clock==time.CLOCK_MONOTONIC:return mono
                    return real(clock)
                with mock.patch("time.clock_gettime",side_effect=elapsed):
                    active=owner("authorize_local_connector",{**key,"choice":"watch_one_local_source","duration_seconds":60})
                    self.assertEqual(active["state"],"active")
                    self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
                    watch=owner._watch
                    frozen={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                    source.write_bytes(b"Changed during simulated sleep.\n")
                    now[0]+=61 # Actual runtime did not wait; elapsed includes modeled suspend.
                    with mock.patch.object(watch,"_metadata_stamp",side_effect=AssertionError("Overdue metadata read")) as meta, \
                            mock.patch.object(watch,"_read",side_effect=AssertionError("Overdue content read")) as read:
                        stopped=owner("read_local_connector",{})
                        self.assertEqual((stopped["state"],stopped["health"],stopped["fetch_attempts"]),("expired","not_current",0))
                        self.assertEqual(owner("run_local_connector",key),stopped)
                        meta.assert_not_called();read.assert_not_called()
                    self.assertFalse(watch.active())
                    self.assertNotIn("selection",stopped)
                    self.assertEqual({p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")},frozen)
                    body={**record["body"],"title":"Independent local work remains available"}
                    self.assertEqual(action(workspace,"save_draft",{"revision":record["revision"],"body":body})["state"],"saved")
            finally:
                owner._stop_connector()

    @skipUnless(hasattr(time,"CLOCK_BOOTTIME"),"Linux suspend-inclusive clock required")
    def test_clock_loss_discards_authority_and_does_not_revive(self):
        with TemporaryDirectory() as temporary:
            owner,workspace,source,record,key=self.select(Path(temporary))
            try:
                grant={**key,"choice":"authorize_one_local_source","duration_seconds":60}
                self.assertEqual(owner("authorize_local_connector",grant)["state"],"active")
                self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
                watch=owner._watch
                frozen={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                with mock.patch("time.clock_gettime",side_effect=OSError("clock unavailable")), \
                        mock.patch.object(watch,"_read",side_effect=AssertionError("Invalid-clock read")) as read:
                    self.assertEqual(owner("run_local_connector",key),{"state":"unavailable"})
                    read.assert_not_called()
                self.assertFalse(watch.active())
                self.assertEqual(owner("read_local_connector",{})["state"],"unavailable")
                self.assertEqual(owner("authorize_local_connector",grant),{"state":"unavailable"})
                self.assertEqual({p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")},frozen)
            finally:
                owner._stop_connector()

    @skipUnless(hasattr(time,"CLOCK_BOOTTIME"),"Linux suspend-inclusive clock required")
    def test_grant_expiry_during_actual_file_read_blocks_staging(self):
        with TemporaryDirectory() as temporary:
            owner,workspace,source,record,key=self.select(Path(temporary))
            try:
                now=[2000.0]
                real=time.clock_gettime
                # Preserve a plausible paired clock baseline: suspend moves
                # BOOTTIME only; MONOTONIC remains fixed in this challenge.
                mono=now[0]-10.0
                def elapsed(clock):
                    if clock==time.CLOCK_BOOTTIME:return now[0]
                    if clock==time.CLOCK_MONOTONIC:return mono
                    return real(clock)
                with mock.patch("time.clock_gettime",side_effect=elapsed):
                    self.assertEqual(owner("authorize_local_connector",{**key,"choice":"authorize_one_local_source","duration_seconds":60})["state"],"active")
                    self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
                    watch=owner._watch
                    frozen={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                    source.write_bytes(b"Changed before elapsed challenge.\n")
                    original_read=watch._read
                    def read_then_elapsed(*args):
                        result=original_read(*args)
                        now[0]+=61
                        return result
                    with mock.patch.object(watch,"_read",side_effect=read_then_elapsed) as read:
                        result=owner("run_local_connector",key)
                        self.assertEqual((result["state"],result["fetch_attempts"]),("expired",1))
                        read.assert_called_once()
                    self.assertFalse(watch.active())
                    self.assertEqual(owner("run_local_connector",key),result)
                    self.assertEqual({p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")},frozen)
            finally:
                owner._stop_connector()

    def test_unavailable_suspend_clock_refuses_new_grant(self):
        with TemporaryDirectory() as temporary:
            owner,workspace,source,record,key=self.select(Path(temporary))
            try:
                frozen={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                grant={**key,"choice":"authorize_one_local_source","duration_seconds":60}
                with mock.patch("time.clock_gettime",side_effect=OSError("not available")):
                    self.assertEqual(owner("authorize_local_connector",grant),{"state":"unavailable"})
                self.assertIsNone(owner._grant)
                self.assertIsNone(owner._watch)
                self.assertEqual(owner("authorize_local_connector",grant),{"state":"unavailable"})
                self.assertEqual({p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")},frozen)
            finally:
                owner._stop_connector()
