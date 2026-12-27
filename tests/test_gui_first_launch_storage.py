"""Actual disposable SQLite, never normal user data or GUI proof."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from engine.python.draft_store import DraftStore
from scripts.b1_guest_suspend.gui_first_launch_storage import Held, verify_empty
import sqlite3


class ExactEmptyWitness(TestCase):
    def test_real_initial_draft_has_only_opaque_seed_and_zero_committed_rows(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);db=DraftStore(root/"drafts-v1.sqlite3")
            db.initial();(root/"drafts-v1.sqlite3").chmod(0o600)
            writer=root/".productbrain.writer";writer.touch(mode=0o600)
            owner=root/".productbrain.owner.json";owner.write_text("{}");owner.chmod(0o600)
            first=verify_empty(root,owner_live=True)
            owner.unlink()
            self.assertEqual(verify_empty(root,owner_live=False),first)
            current=db.initial();current["body"]["title"]="fictional imported sample"
            db.save(current["product"],current["draft"],0,current["body"])
            with self.assertRaises(Held):verify_empty(root,owner_live=False)
            db.close()

    def test_unknown_or_nonempty_evidence_storage_refuses(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);db=DraftStore(root/"drafts-v1.sqlite3");db.initial();db.close()
            (root/"drafts-v1.sqlite3").chmod(0o600);(root/".productbrain.writer").touch(mode=0o600)
            unknown=root/"unrecognized.json";unknown.write_text("sample")
            with self.assertRaises(Held):verify_empty(root,owner_live=False)
            unknown.unlink()
            evidence=root/"evidence-v1.sqlite3"
            with sqlite3.connect(evidence) as e:
                e.execute("CREATE TABLE evidence_revisions (title TEXT)")
            evidence.chmod(0o600)
            verify_empty(root,owner_live=False)
            with sqlite3.connect(evidence) as e:e.execute("INSERT INTO evidence_revisions VALUES ('sample')")
            with self.assertRaises(Held):verify_empty(root,owner_live=False)

    def test_storage_refuses_live_sidecar_and_multiple_draft_heads(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);db=DraftStore(root/"drafts-v1.sqlite3");db.initial()
            (root/"drafts-v1.sqlite3").chmod(0o600);(root/".productbrain.writer").touch(mode=0o600)
            side=root/"drafts-v1.sqlite3-wal";side.touch(mode=0o600)
            with self.assertRaises(Held):verify_empty(root,owner_live=False)
            side.unlink();current=db.initial();current["body"]["title"]="saved sample"
            db.save(current["product"],current["draft"],0,current["body"])
            with self.assertRaises(Held):verify_empty(root,owner_live=False)
            db.close()
