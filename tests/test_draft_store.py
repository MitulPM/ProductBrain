from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_store import DraftConflict, DraftStore

PRODUCT = "1" * 32
OTHER = "2" * 32
DRAFT = "3" * 32
CASE = "4" * 32
BODY = {"title":"Guest comments","active_case":CASE,"cases":[
    {"id":CASE,"name":"Guests","condition":"Invited guests only","outcome":None},
]}


class DraftStoreTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="ProductBrain draft café ")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "decisions.sqlite3"

    def open(self):
        db = DraftStore(self.path)
        self.addCleanup(db.close)
        return db

    def test_durable_receipt_and_exact_active_case_after_process_storage_reopen(self):
        first = DraftStore(self.path)
        stamp = first.save(PRODUCT, DRAFT, 0, BODY)
        first.close()
        fresh = self.open()
        self.assertEqual(fresh.read(PRODUCT, DRAFT), {**stamp, "body": BODY})

    def test_fresh_process_resolves_saved_case_and_prior_revision(self):
        store = self.open()
        old = store.save(PRODUCT, DRAFT, 0, BODY)
        renamed = deepcopy(BODY)
        renamed["cases"][0]["name"] = "Eligible new guests"
        renamed["cases"][0]["outcome"] = "Can comment"
        new = store.save(PRODUCT, DRAFT, 1, renamed)
        reader = (
            "import json,sys; from engine.python.draft_store import DraftStore; "
            "s=DraftStore(sys.argv[1]); "
            "print(json.dumps([s.read(sys.argv[2],sys.argv[3]),s.read(sys.argv[2],sys.argv[3],1)])); "
            "s.close()"
        )
        observations = subprocess.check_output(
            [sys.executable, "-c", reader, str(self.path), PRODUCT, DRAFT], timeout=5,
        )
        self.assertEqual(json.loads(observations), [
            {**new, "body": renamed}, {**old, "body": BODY},
        ])
        self.assertEqual(renamed["cases"][0]["id"], BODY["cases"][0]["id"])

    def test_competing_edit_does_not_overwrite_and_title_collision_is_isolated(self):
        first, second = self.open(), self.open()
        first.save(PRODUCT, DRAFT, 0, BODY)
        other = deepcopy(BODY)
        other["cases"][0]["condition"] = "Separate product"
        second.save(OTHER, DRAFT, 0, other)
        edit = deepcopy(BODY)
        edit["cases"][0]["outcome"] = "Keep editing rights"
        first.save(PRODUCT, DRAFT, 1, edit)
        with self.assertRaises(DraftConflict) as stale:
            second.save(PRODUCT, DRAFT, 1, BODY)
        self.assertEqual(stale.exception.revision, 2)
        self.assertEqual(second.read(PRODUCT, DRAFT)["body"], edit)
        self.assertEqual(second.read(PRODUCT, DRAFT, 1)["body"], BODY)
        self.assertEqual(second.read(OTHER, DRAFT)["body"], other)

    def test_unknown_existing_schema_is_not_modified(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE historical_evidence (body BLOB)")
            db.execute("INSERT INTO historical_evidence VALUES (?)", (b"retained",))
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "existing unversioned database"):
            DraftStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_error_after_head_update_rolls_back_and_old_revision_survives(self):
        store = self.open()
        first = store.save(PRODUCT, DRAFT, 0, BODY)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER fixture_failure BEFORE INSERT ON draft_revisions
                WHEN NEW.revision=2 BEGIN SELECT RAISE(ABORT,'fixture write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            store.save(PRODUCT, DRAFT, 1, BODY)
        self.assertEqual(store.read(PRODUCT, DRAFT), {**first, "body": BODY})
        self.assertIsNone(store.read(PRODUCT, DRAFT, 2))
