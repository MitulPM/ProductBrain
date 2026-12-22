"""Exact archived records available only through an ephemeral selected owner token."""
import os
import socket
import unittest
from unittest.mock import patch
from engine.python.legacy_archive_owner import LegacyArchiveOwner
import test_legacy_archive
from test_approval_owner_ipc import owner


class LegacyOwnerTests(unittest.TestCase):
    setUp = test_legacy_archive.LegacyArchiveTests.setUp
    def test_token_binding_and_immutable_bytes(self):
        api = LegacyArchiveOwner()
        read = lambda selection, kind="source", index=0: api("read_legacy_archive_record",
              {"selection":selection,"kind":kind,"index":index})
        self.assertEqual(read("forged"), {"state":"unavailable"})
        raw = self.file.read_bytes()
        summary = api("select_legacy_archive", {"path":str(self.file)})
        token = summary["selection"]
        self.assertEqual(summary["source_count"],1)
        self.assertEqual(summary["current_authority"],"none")
        self.assertNotIn("path",summary)
        self.assertEqual(read(token)["record"]["text"],self.text)
        self.assertEqual(read(token)["record"]["reference"],self.version+"#text")
        self.assertEqual(read(token,"receipt")["record"]["receipt_json"],self.receipt)
        self.assertEqual(read(token,index=1),{"state":"unavailable"})
        self.assertEqual(read(token,index=True),{"state":"unavailable"})
        self.assertEqual(api("read_legacy_archive_record",{"selection":token,"kind":"source",
                          "index":0,"path":str(self.file)}),{"state":"unavailable"})
        self.assertEqual(self.file.read_bytes(),raw)
        # Identical bytes at a different inode are a different selection.
        replacement=self.root/"replacement"
        replacement.write_bytes(raw)
        replacement.chmod(0o600)
        replacement.replace(self.file)
        self.assertEqual(read(token),{"state":"unavailable"})
        self.assertEqual(read(token),{"state":"unavailable"})
        new=api("select_legacy_archive",{"path":str(self.file)})["selection"]
        self.assertNotEqual(new,token)
        self.assertEqual(api("select_legacy_archive",None),{"state":"cancelled"})
        self.assertEqual(read(new),{"state":"unavailable"})

    def test_recheck_is_read_only_same_identity_and_no_expiry_extension(self):
        api=LegacyArchiveOwner()
        raw=self.file.read_bytes()
        with patch("engine.python.legacy_archive_owner.monotonic",return_value=100):
            summary=api("select_legacy_archive",{"path":str(self.file)})
        token=summary["selection"]
        check=lambda:api("recheck_legacy_archive",{"selection":token})
        with patch("engine.python.legacy_archive_owner.monotonic",return_value=699):
            self.assertEqual(check(),{"state":"historical_archive_rechecked","selection":token,
                                      "archive_sha256":summary["archive_sha256"],"current_authority":"none"})
            self.assertEqual(api("recheck_legacy_archive",{"selection":token,"path":str(self.file)}),{"state":"unavailable"})
        with patch("engine.python.legacy_archive_owner.monotonic",return_value=700):
            self.assertEqual(check(),{"state":"unavailable"})
        token=api("select_legacy_archive",{"path":str(self.file)})["selection"]
        replacement=self.root/"replacement"
        replacement.write_bytes(raw);replacement.chmod(0o600);replacement.replace(self.file)
        self.assertEqual(check(),{"state":"unavailable"})
        self.assertEqual(check(),{"state":"unavailable"})
        self.assertEqual(self.file.read_bytes(),raw)

    def test_expiry_and_close(self):
        api=LegacyArchiveOwner()
        with patch("engine.python.legacy_archive_owner.monotonic",return_value=100):
            token=api("select_legacy_archive",{"path":str(self.file)})["selection"]
        with patch("engine.python.legacy_archive_owner.monotonic",return_value=700):
            self.assertEqual(api("read_legacy_archive_record",{"selection":token,"kind":"source","index":0}),
                             {"state":"unavailable"})
        token=api("select_legacy_archive",{"path":str(self.file)})["selection"]
        self.assertEqual(api("close_legacy_archive",{"selection":token}),{"state":"closed"})
        self.assertEqual(api("close_legacy_archive",{"selection":token}),{"state":"unavailable"})

    def test_authenticated_ordinary_owner_and_restart(self):
        # Local restricted executors may deny AF_UNIX bind; CI must exercise it.
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.bind(str(self.root/"socket-probe"))
        except PermissionError:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                raise
            self.skipTest("Local executor denies AF_UNIX bind; hosted required")
        workspace=self.root/"work"; runtime=self.root/"run"
        workspace.mkdir(mode=0o700); runtime.mkdir(mode=0o700)
        raw=self.file.read_bytes()
        with owner(workspace,runtime) as send:
            # Authenticated native command boundary; path never exposed to renderer.
            before=send("read_draft",None)["record"]
            summary=send("select_legacy_archive",{"path":str(self.file)})
            token=summary["selection"]
            packet={"selection":token,"kind":"source","index":0}
            self.assertEqual(send("read_legacy_archive_record",packet)["record"]["text"],self.text)
            self.assertEqual(send("recheck_legacy_archive",{"selection":token})["state"],"historical_archive_rechecked")
            from engine.python.workspace_ipc import LocalPeerError
            with self.assertRaises((LocalPeerError, OSError)):
                send("read_legacy_archive_record",packet,authenticated=False)
            with self.assertRaises((LocalPeerError, OSError)):
                send("recheck_legacy_archive",{"selection":token},authenticated=False)
            self.assertEqual(send("read_draft",None)["record"],before)
        with owner(workspace,runtime) as send:
            self.assertEqual(send("read_legacy_archive_record",packet),{"state":"unavailable"})
            self.assertEqual(send("read_draft",None)["record"],before)
        self.assertEqual(self.file.read_bytes(),raw)
        self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
