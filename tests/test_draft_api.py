from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sqlite3
from contextlib import closing
from copy import deepcopy

from engine.python.draft_api import action


class DraftActionTest(unittest.TestCase):
    def test_default_identity_is_stable_and_save_ack_does_not_approve(self):
        with TemporaryDirectory(prefix="PB draft action ") as directory:
            before = action(directory, "read_draft", None)["record"]
            self.assertEqual(before["revision"], 0)
            self.assertIsNone(before["receipt"])
            self.assertEqual(action(directory, "read_draft", None)["record"], before)
            case = before["body"]["cases"][0]
            case.update(name="Invited guests", condition="New guests only", outcome=None)
            ack = action(directory, "save_draft", {"revision": 0, "body": before["body"]})
            self.assertEqual(ack["state"], "saved")
            observed = action(directory, "read_draft", None)["record"]
            self.assertEqual(observed["body"], before["body"])
            self.assertEqual(observed["receipt"], ack["receipt"])
            self.assertNotIn("approval", observed)
            self.assertEqual(action(directory, "save_draft", {"revision": 0, "body": before["body"]}),
                             {"state": "conflict", "revision": 1})
            self.assertEqual(action(directory, "read_draft", None)["record"], observed)

    def test_refuses_draft_database_symlink(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "unrelated"
            outside.write_bytes(b"unchanged")
            (root / "drafts-v1.sqlite3").symlink_to(outside)
            self.assertEqual(action(root, "read_draft", None), {"state": "unavailable"})
            self.assertEqual(outside.read_bytes(), b"unchanged")

    def test_real_storage_denial_recovery_keeps_exact_prior_revision(self):
        with TemporaryDirectory(prefix="PB draft denial ") as directory:
            root=Path(directory)
            start=action(root,"read_draft",None)["record"]
            body=start["body"]
            old=body["cases"][0]
            old.update(name="Guests",condition="New guests only",outcome="Can comment")
            ack=action(root,"save_draft",{"revision":0,"body":body})
            edited=deepcopy(body)
            edited["cases"][0].update(name="Renamed",outcome="Can comment and react")
            db=root/"drafts-v1.sqlite3"
            raw=db.read_bytes()
            with closing(sqlite3.connect(db)) as lock:
                lock.execute("BEGIN IMMEDIATE")
                try:
                    self.assertEqual(action(root,"save_draft",{"revision":1,"body":edited}),{"state":"unavailable"})
                    self.assertEqual(db.read_bytes(),raw)
                finally:
                    lock.rollback()
            self.assertEqual(db.read_bytes(),raw)
            new=action(root,"save_draft",{"revision":1,"body":edited})
            self.assertEqual(new["state"],"saved")
            confirmed=action(root,"read_draft",None)["record"]
            self.assertEqual(confirmed["revision"],2)
            self.assertEqual(confirmed["body"],edited)
            scope={k:confirmed[k] for k in ("product","draft","receipt","revision")}
            reply=action(root,"read_draft",{**scope,"mode":"previous_saved_case","case_id":old["id"]})
            self.assertEqual(reply["state"],"previous_saved_case")
            self.assertEqual(reply["previous"]["case"],old)
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as reader:
                self.assertEqual(reader.execute("SELECT receipt FROM draft_revisions ORDER BY revision").fetchall(),
                    [(ack["receipt"],),(new["receipt"],)])
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
