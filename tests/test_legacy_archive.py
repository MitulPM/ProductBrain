"""Sealed archive boundary tests; no current workspace or real owner data."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from engine.python import legacy_archive

# DDL from peeled v0.0.1 commit 20e3370. A full pinned-source replay (both
# releases) is independent of this small, deterministic regression fixture.
SCHEMA = """
CREATE TABLE versions (
                    version_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL, payload TEXT NOT NULL
                );
CREATE INDEX source_history ON versions(source_id, recorded_at);
CREATE TABLE embeddings (
            model_key TEXT NOT NULL,
            version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
            dimensions INTEGER NOT NULL CHECK (dimensions > 0),
            vector BLOB NOT NULL,
            content_hash TEXT NOT NULL,
            computed_at TEXT NOT NULL,
            PRIMARY KEY (model_key, version_id)
        );
CREATE TABLE graph_proposal_jobs (
            proposal_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL
        );
CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL,
                checksum TEXT NOT NULL
            );
"""


class LegacyArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.file = self.root / "archive.sqlite3"
        self.text = "Exact legacy source.\r\n\u03bb\r\n"
        self.raw = json.dumps({"id": "source", "text": self.text}, sort_keys=True, ensure_ascii=True)
        self.version = sha256(self.raw.encode()).hexdigest()
        self.receipt = '{"historical": true}'
        with closing(sqlite3.connect(self.file)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO schema_migrations VALUES (1,?,?)",
                       ("2026-01-02", legacy_archive._MIGRATION[0]))
            db.execute("INSERT INTO versions VALUES (?,?,?,?)",
                       (self.version, "source", "2026-01-02", self.raw))
            db.execute("INSERT INTO graph_proposal_jobs VALUES (?,?,?)",
                       ("proposal", "a"*64, self.receipt))
        self.file.chmod(0o600)

    def unchanged_after(self, path, operation, exception=ValueError):
        before = self.file.read_bytes()
        with self.assertRaises(exception):
            operation(path)
        self.assertEqual(self.file.read_bytes(), before)

    def test_exact_archive_sources_and_receipts_are_not_current_approval(self):
        before = self.file.read_bytes()
        result = legacy_archive.inspect_backup(self.file)
        self.assertEqual(result["archive_sha256"], sha256(before).hexdigest())
        self.assertEqual(result["format"], "released-v1")
        self.assertEqual(result["sources"][0]["text"], self.text)
        self.assertEqual(result["sources"][0]["payload_json"], self.raw)
        self.assertEqual(result["sources"][0]["reference"], self.version+"#text")
        self.assertEqual(result["historical_receipts"][0]["receipt_json"], self.receipt)
        self.assertEqual(result["current_authority"], "none")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_refuses_mutated_schema_checksum_and_content(self):
        mutations = [
            ("CREATE TABLE stray(unsafe TEXT)", ()),
            ("UPDATE schema_migrations SET checksum=?", ("0"*64,)),
            ("UPDATE versions SET payload=?", ('{"id":"source","text":"changed"}',)),
        ]
        for sql, params in mutations:
            with self.subTest(sql=sql):
                original = self.file.read_bytes()
                with closing(sqlite3.connect(self.file)) as db, db:
                    db.execute(sql, params)
                self.unchanged_after(self.file, legacy_archive.inspect_backup)
                self.file.write_bytes(original)

    def test_refuses_symlink_hardlink_and_nonprivate_file(self):
        link = self.root/"link.sqlite3"
        link.symlink_to(self.file)
        self.unchanged_after(link, legacy_archive.inspect_backup, OSError)
        link.unlink()
        link.symlink_to(self.root, target_is_directory=True)
        self.unchanged_after(link/self.file.name, legacy_archive.inspect_backup, OSError)
        link.unlink()
        os.link(self.file, link)
        self.unchanged_after(self.file, legacy_archive.inspect_backup)
        link.unlink()
        self.file.chmod(0o644)
        self.unchanged_after(self.file, legacy_archive.inspect_backup)

    def test_refuses_sidecar_open_wal_and_oversize(self):
        for suffix in ("-wal","-shm","-journal"):
            sidecar = self.file.with_name(self.file.name+suffix)
            sidecar.symlink_to(self.file)
            self.unchanged_after(self.file, legacy_archive.inspect_backup)
            sidecar.unlink()
        with patch.object(legacy_archive,"MAX_ARCHIVE",100):
            self.unchanged_after(self.file,legacy_archive.inspect_backup)
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("PRAGMA journal_mode=WAL")
        self.unchanged_after(self.file,legacy_archive.inspect_backup)
