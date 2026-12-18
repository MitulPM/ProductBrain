"""Legacy snapshot inventory never opens or updates the source database in SQLite."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from productbrain.legacy_snapshot import inventory_snapshot
from productbrain.migrations import migrate
from productbrain.store import Store, write_records


def row(key, kind="decision", text="A fictional sharing rule.", **extra):
    return dict(id=key, title=key, kind=kind, synthetic=True, date="2026-03-01",
                text=text, entities={}, edges=[], **extra)


def source_files(path):
    return {file.name: sha256(file.read_bytes()).hexdigest()
            for file in path.parent.glob(path.name + "*") if file.is_file()}


class LegacyInventory(unittest.TestCase):
    def test_exact_record_types_are_itemized_and_original_stays_identical(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "legacy.sqlite3"
            store = Store(p)
            store.ingest([row("single-decision"), row("same-decision"),
                         row("same-decision", text="A different version of the fictional rule."),
                         row("only-evidence", "observation", edges_unused=True)])
            with sqlite3.connect(p) as conn:
                write_records(conn, [row("classification-conflict", provenance={"entity_type": "claim"})])
                bad = "{" + '"not":"a valid record"}'
                conn.execute("INSERT INTO versions VALUES (?,?,?,?)",
                             (sha256(bad.encode()).hexdigest(), "bad", "2026-04-01T10:00:00+00:00", bad))
            old = source_files(p)
            observed = inventory_snapshot(p)
            self.assertEqual(observed["sourceSha256"], old[p.name])
            self.assertEqual(observed["schema"], 0)
            self.assertEqual(observed["counts"], {"draft-candidate": 1, "choose-exact-version": 2,
                                                 "retained-evidence": 1, "omitted": 2})
            self.assertEqual({item["reason"] for item in observed["records"] if item["status"] == "omitted"},
                             {"invalid-legacy-record", "conflicting-source-classification"})
            self.assertEqual(source_files(p), old)
            self.assertNotIn("A fictional sharing rule.", json.dumps(observed))
            self.assertEqual(inventory_snapshot(p), observed)

    def test_supported_migrated_backup_and_unsupported_db(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "supported.sqlite3"
            Store(path).ingest([row("decision")])
            migrate(path, Path(d) / "migration-backup.sqlite3")
            before = source_files(path)
            result = inventory_snapshot(path)
            self.assertEqual(result["schema"], 5)
            self.assertEqual(result["counts"], {"draft-candidate": 1})
            self.assertIn("native_proposal_receipts", result["retainedTables"])
            self.assertEqual(source_files(path), before)
            other = Path(d) / "other.sqlite3"
            with sqlite3.connect(other) as conn:
                conn.execute("CREATE TABLE test(id INTEGER)")
            before = source_files(other)
            result = inventory_snapshot(other)
            self.assertEqual(result["status"], "unsupported")
            self.assertEqual(result["records"], [])
            self.assertEqual(result["omissions"], [{"reason": "unsupported-schema"}])
            self.assertEqual(source_files(other), before)

    def test_open_sidecars_fail_closed_and_cli_never_uses_default_store(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "legacy.sqlite3"
            Store(path).ingest([row("fixture")])
            wal = Path(str(path) + "-wal")
            wal.write_bytes(b"fictional uncheckpointed journal guard")
            before = source_files(path)
            with self.assertRaisesRegex(ValueError, "closed SQLite backup"):
                inventory_snapshot(path)
            self.assertEqual(source_files(path), before)
            wal.unlink()
            unwanted = Path(d) / "do-not-create.sqlite3"
            r = subprocess.run([sys.executable, "-m", "productbrain", "--db", str(unwanted),
                                "legacy-dry-run", str(path)], check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(r.stdout)["counts"], {"draft-candidate": 1})
            self.assertFalse(unwanted.exists())


if __name__ == "__main__":
    unittest.main()
