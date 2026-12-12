import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from productbrain.migrations import migrate, restore
from productbrain.proposals import jobs, review
from productbrain.store import Store
from scripts.prepare_agent_demo import prepare

DATA = Path(__file__).resolve().parents[1] / "data"


def evidence_state(store):
    response = store.query("Why was social login deprioritized?", as_of="2026-03-31")
    return {key: value for key, value in response.items() if key != "request_id"}


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.original_path = self.directory / "original.sqlite3"
        self.original = Store(self.original_path)
        self.copy_path = self.directory / "candidate.sqlite3"
        self.backup_path = self.directory / "backup.sqlite3"

    def test_migration_and_restore_preserve_history_and_receipts(self):
        for name in ("reference", "update"):
            self.original.ingest(json.loads((DATA / f"{name}.json").read_text()))
        proposal = prepare(DATA / "agent-demo")
        self.assertEqual(review(self.original, proposal)["status"], "ok")
        versions = self.original.history()
        receipts = jobs(self.original)
        expected_context = evidence_state(self.original)
        original_digest = hashlib.sha256(self.original_path.read_bytes()).hexdigest()
        restore(self.original_path, self.copy_path)

        self.assertEqual(migrate(self.copy_path, self.backup_path)["applied"], [1, 2, 3, 4, 5])
        self.assertEqual(migrate(self.copy_path, self.backup_path)["applied"], [])
        candidate = Store(self.copy_path)
        self.assertEqual(candidate.history(), versions)
        self.assertEqual(jobs(candidate), receipts)
        self.assertEqual(candidate.source(versions[0]["version_id"]), versions[0])
        self.assertEqual(evidence_state(candidate), expected_context)
        self.assertEqual(review(candidate, proposal)["status"], "duplicate")

        restored_path = self.directory / "restored.sqlite3"
        restore(self.backup_path, restored_path)
        restored = Store(restored_path)
        self.assertEqual(restored.history(), versions)
        self.assertEqual(evidence_state(restored), expected_context)
        self.assertEqual(review(restored, proposal)["status"], "duplicate")
        with closing(sqlite3.connect(restored_path)) as connection:
            self.assertIsNone(connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'embeddings'"
            ).fetchone())
        self.assertEqual(hashlib.sha256(self.original_path.read_bytes()).hexdigest(), original_digest)

    def test_backup_never_overwrites_and_checksum_mismatch_fails(self):
        restore(self.original_path, self.copy_path)
        self.backup_path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            migrate(self.copy_path, self.backup_path)
        self.assertEqual(self.backup_path.read_bytes(), b"keep")
        with closing(sqlite3.connect(self.copy_path)) as connection:
            self.assertIsNone(connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'schema_migrations'"
            ).fetchone())

        migrate(self.copy_path, self.directory / "new-backup.sqlite3")
        with closing(sqlite3.connect(self.copy_path)) as connection, connection:
            connection.execute("UPDATE schema_migrations SET checksum = 'wrong' WHERE version = 1")
        with self.assertRaisesRegex(ValueError, "migration checksum"):
            migrate(self.copy_path, self.directory / "unused.sqlite3")
        self.assertFalse((self.directory / "unused.sqlite3").exists())
