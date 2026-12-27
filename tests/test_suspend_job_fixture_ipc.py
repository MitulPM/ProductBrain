"""Actual local owner boundary, not an OS sleep or installed GUI test."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from contextlib import closing
import sqlite3
import time

from engine.python.job_fixture import SUSPEND_FILE
from test_approval_owner_ipc import owner


class SuspendJobFixtureIPC(TestCase):
    def test_existing_fixture_marker_only_real_owner_and_cold_receipts(self):
        with TemporaryDirectory(prefix="pb-suspend-ipc-") as directory:
            root=Path(directory);runtime=root/"run";runtime.mkdir(mode=0o700)
            workspace=root/"org.productbrain.desktop"/"workspace-v1"
            workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
            path=workspace/SUSPEND_FILE
            with owner(workspace,runtime) as send:
                self.assertEqual(send("job_fixture","suspend-prepare"),{"state":"unavailable"})
                self.assertFalse(path.exists())
            (root/".productbrain-draft-smoke").write_bytes(b"fixture!\n")
            with owner(workspace,runtime) as send:
                self.assertEqual(send("job_fixture","suspend-ack"),{"state":"unavailable"})
                prepared=send("job_fixture","suspend-prepare")
                self.assertEqual(set(prepared),{"state","expires","fence"})
                self.assertEqual(prepared["state"],"suspend_prepared")
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                    original=db.execute("SELECT job,receipt FROM results").fetchall()
                    self.assertEqual(len(original),1)
                before=path.read_bytes()
                for action in ("suspend-prepare","suspend-resume","suspend-ack","suspend-reopen"):
                    self.assertEqual(send("job_fixture",action),{"state":"unavailable"})
                self.assertEqual(path.read_bytes(),before)
                # Real wall-clock lease expiry; no fake clock or OS sleep claim.
                deadline=time.monotonic()+17
                while time.time_ns()//1_000_000 < prepared["expires"]:
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.05)
                resumed=send("job_fixture","suspend-resume")
                self.assertEqual(resumed,{"state":"suspend_resumed","former_denied":True,"fresh_fence":prepared["fence"]+1,"results":2})
                self.assertEqual(send("job_fixture","suspend-resume"),{"state":"unavailable"})
                self.assertEqual(send("job_fixture","suspend-ack"),{"state":"suspend_acknowledged","receipt":original[0][1]})
                self.assertEqual(send("job_fixture","suspend-ack"),{"state":"unavailable"})
                expected=send("job_fixture","suspend-reopen")
                self.assertEqual(expected["receipts"][0],original[0][1])
                self.assertEqual(expected["results"],2)
                before=path.read_bytes()
            with owner(workspace,runtime) as send:
                self.assertEqual(send("job_fixture","suspend-reopen"),expected)
                self.assertEqual(send("job_fixture","suspend-reopen"),expected)
                self.assertEqual(send("job_fixture","suspend-prepare"),{"state":"unavailable"})
            self.assertEqual(path.read_bytes(),before)
