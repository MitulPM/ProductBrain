"""Explicit SQLite migrations and verified, non-overwriting local backups."""

import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS = {
    1: """
        CREATE TABLE embeddings (
            model_key TEXT NOT NULL,
            version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
            dimensions INTEGER NOT NULL CHECK (dimensions > 0),
            vector BLOB NOT NULL,
            content_hash TEXT NOT NULL,
            computed_at TEXT NOT NULL,
            PRIMARY KEY (model_key, version_id)
        )
    """
}


def _open(path, mode):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode={mode}", uri=True)


def _check_integrity(connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("SQLite foreign-key check failed")


def _copy(source, target):
    """Copy a SQLite snapshot to a new 0600 path, keeping existing files intact."""
    target = Path(target)
    with closing(_open(source, "ro")) as reader:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(_open(target, "rw")) as backup:
                reader.backup(backup)
                _check_integrity(backup)
        except BaseException:
            target.unlink()
            raise


def restore(backup_path, destination):
    """Restore to a fresh path so application rollback cannot overwrite a database."""
    _copy(backup_path, destination)
    return {"status": "ok", "restored_path": str(destination)}


def migrate(path, backup_path):
    """Apply outstanding migrations once, backing up before the first schema write."""
    with closing(_open(path, "rw")) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        # A second read-only connection can copy the last committed snapshot while
        # this connection reserves the only writer slot.
        connection.execute("BEGIN IMMEDIATE")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        columns = {row[1] for row in connection.execute("PRAGMA table_info(versions)")}
        if not {"version_id", "source_id", "recorded_at", "payload"} <= columns:
            raise ValueError("Expected an existing ProductBrain database")
        recorded = {}
        if "schema_migrations" in tables:
            recorded = dict(connection.execute("SELECT version, checksum FROM schema_migrations"))
        checksums = {version: hashlib.sha256(sql.encode()).hexdigest()
                     for version, sql in MIGRATIONS.items()}
        if any(checksums.get(version) != checksum for version, checksum in recorded.items()):
            raise ValueError("Unknown or changed migration checksum")
        if list(recorded) and sorted(recorded) != list(MIGRATIONS)[:len(recorded)]:
            raise ValueError("Migration history has a gap")
        pending = {version: sql for version, sql in MIGRATIONS.items() if version not in recorded}
        if not pending:
            return {"status": "ok", "applied": [], "backup_path": None}
        _copy(path, backup_path)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL,
                checksum TEXT NOT NULL
            )
        """)
        for version, sql in pending.items():
            connection.execute(sql)
            connection.execute(
                "INSERT INTO schema_migrations VALUES (?, ?, ?)",
                (version, datetime.now(timezone.utc).isoformat(), checksums[version]),
            )
        _check_integrity(connection)
        return {"status": "ok", "applied": list(pending), "backup_path": str(backup_path)}
