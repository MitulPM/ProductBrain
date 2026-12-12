"""Migration 2 integrity, recovery and legacy behavior on disposable files."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from productbrain import migrations, projection, proposals
from productbrain.evaluation import evaluate
from productbrain.store import Store, write_records
from productbrain.web import create_server
from scripts.prepare_agent_demo import prepare

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def acquire(path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    return closing(connection)


def cli(path, *args):
    return json.loads(subprocess.check_output([sys.executable, "-m", "productbrain", "--db", str(path), *args]))


def api_state(store, version):
    server = create_server(store)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        paths = ["v1/history", "v2/graph", "v2/timeline?as_of=2026-03-31", f"v1/sources/{version}", "v1/jobs"]
        return [json.load(response)
                for path in paths
                for response in _response(f"http://127.0.0.1:{server.server_port}/api/{path}")]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)


def _response(url):
    with urlopen(url, timeout=5) as response:
        yield response


def stable(report):
    keys = ("queries", "recall_at_k", "precision_at_k", "mrr", "citation_correctness",
            "status_accuracy", "historical_temporal_accuracy")
    return report["fixture_sha256"], {mode: {k: row[k] for k in keys} for mode, row in report["summary"].items()}


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "workspace.sqlite3"
        self.backup = self.root / "backup.sqlite3"
        self.store = Store(self.path)

    def seed(self):
        for name in ("reference", "update"):
            self.store.ingest(json.loads((DATA / f"{name}.json").read_text()))
        proposal = prepare(DATA / "agent-demo")
        group = [item["id"] for item in proposal["entities"]]
        rejected = [item["id"] for item in proposal["claims"][:1]]
        self.assertEqual(proposals.review(self.store, proposal, group, rejected_ids=rejected)["status"], "ok")
        return proposal, group, rejected

    def test_history_citations_workbench_and_repeat_migration(self):
        proposal, accepted, rejected = self.seed()
        history = self.store.history()
        version = history[0]["version_id"]
        before = api_state(self.store, version)
        self.assertEqual(cli(self.path, "migrate", "--backup", str(self.backup))["applied"], [1, 2, 3, 4, 5])
        self.assertEqual(api_state(self.store, version), before)
        self.assertEqual(cli(self.path, "source", version), self.store.source(version))
        self.assertEqual(cli(self.path, "timeline"), history)
        self.assertEqual(proposals.review(self.store, proposal, accepted, rejected_ids=rejected)["status"], "duplicate")
        self.assertEqual(migrations.migrate(self.path, self.backup)["applied"], [])
        with acquire(self.path) as connection:
            self.assertEqual(projection.state(connection)["generation"], 0)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM knowledge_passages").fetchone(), (len(history),))
            connection.execute("BEGIN")
            for row in history:
                provenance = row.get("provenance", {})
                product = provenance.get("product_id", "")
                cid = row["version_id"] + "#text"
                reference = projection.resolve_legacy(connection, product, cid)
                self.assertEqual(reference["quote"], row["text"])
                self.assertEqual(reference["source_id"], row["id"])
                self.assertEqual(reference["sha256"], provenance.get("sha256"))
                self.assertEqual(reference["start_line"], provenance.get("start_line"))
                self.assertIsNone(projection.resolve_legacy(connection, "wrong-product", cid))

    def test_migration_one_upgrade_retains_embeddings_and_original_checksum(self):
        version1 = migrations.MIGRATIONS[1]
        reference = self.store.ingest(json.loads((DATA / "reference.json").read_text()))
        self.assertGreater(reference["imported"], 0)
        vid = self.store.history()[0]["version_id"]
        with acquire(self.path) as connection, connection:
            connection.execute(version1)
            connection.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)")
            checksum = hashlib.sha256(version1.encode()).hexdigest()
            connection.execute("INSERT INTO schema_migrations VALUES (1, 'original', ?)", (checksum,))
            row = ("model", vid, 1, b"\x00\x00\x80\x3f", "source-hash", "old")
            connection.execute("INSERT INTO embeddings VALUES (?,?,?,?,?,?)", row)
        self.assertEqual(migrations.migrate(self.path, self.backup)["applied"], [2, 3, 4, 5])
        with acquire(self.path) as connection:
            self.assertEqual(connection.execute("SELECT * FROM embeddings").fetchall(), [row])
            self.assertEqual(connection.execute("SELECT checksum FROM schema_migrations WHERE version=1").fetchone(),
                             (checksum,))

    def test_every_legacy_write_has_a_freshness_disposition(self):
        migrations.migrate(self.path, self.backup)
        records = json.loads((DATA / "reference.json").read_text())
        with acquire(self.path) as connection:
            connection.execute("BEGIN")
            write_records(connection, records)
            self.assertEqual(projection.state(connection)["status"], "stale")
            connection.rollback()
            self.assertEqual(projection.state(connection)["status"], "current")
        self.assertEqual(cli(self.path, "seed")["status"], "ok")
        with acquire(self.path) as connection:
            generation = projection.state(connection)["generation"]
            self.assertEqual(projection.state(connection)["status"], "stale")
            connection.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "projection is stale"):
                projection.resolve_legacy(connection, "", "missing#text")
        cli(self.path, "seed")
        with acquire(self.path) as connection:
            self.assertEqual(projection.state(connection)["generation"], generation)
        self.assertEqual(cli(self.path, "update")["status"], "ok")
        proposal = prepare(DATA / "agent-demo")
        self.assertEqual(proposals.preview(self.store, proposal)["status"], "ok")
        with acquire(self.path) as connection:
            after_update = projection.state(connection)["generation"]
        self.assertGreater(after_update, generation)
        result = proposals.review(self.store, proposal)
        self.assertEqual(result["status"], "ok")
        with acquire(self.path) as connection, connection:
            after_apply = projection.state(connection)["generation"]
            self.assertGreater(after_apply, after_update)
            vid = self.store.history()[0]["version_id"]
            connection.execute("INSERT INTO embeddings VALUES ('model', ?, 1, x'0000803f', 'hash', 'fixture')", (vid,))
        self.assertEqual(proposals.review(self.store, proposal)["status"], "duplicate")
        with acquire(self.path) as connection:
            self.assertEqual(projection.state(connection)["generation"], after_apply)
        self.assertEqual(cli(self.path, "reset")["status"], "reset")
        with acquire(self.path) as connection:
            self.assertGreater(projection.state(connection)["generation"], after_apply)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM embeddings").fetchone(), (0,))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(migrations.migrate(self.path, self.backup)["projection_status"], "stale")
        v2 = json.loads((ROOT / "contracts/examples/proposal-v2-comprehensive.json").read_text())
        self.assertEqual(proposals.review(self.store, v2)["status"], "error")

    def test_determinism_unknown_information_and_identity_non_merging(self):
        self.seed()
        duplicate_labels = {
            "id": "workspace:prefix:unclassified", "title": "Undated", "kind": "note", "synthetic": True,
            "date": None, "text": "Two distinct entities have the same label.",
            "entities": {"alpha": "Same", "beta": "Same"}, "edges": [],
        }
        self.assertEqual(self.store.ingest([duplicate_labels])["status"], "ok")
        copy = self.root / "copy.sqlite3"
        migrations.restore(self.path, copy)
        migrations.migrate(self.path, self.backup)
        migrations.migrate(copy, self.root / "copy-backup.sqlite3")
        with acquire(self.path) as first, acquire(copy) as second:
            for table in first.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'knowledge_%'"):
                name = table[0]
                if name != "knowledge_projection":
                    self.assertEqual(sorted(map(repr, first.execute(f"SELECT * FROM {name}"))),
                                     sorted(map(repr, second.execute(f"SELECT * FROM {name}"))), name)
            self.assertEqual(first.execute("""
                SELECT product_id, identity_id, effective_at, effective_end, attributes, applicability
                FROM knowledge_revisions WHERE identity_id IN ('alpha', 'beta') ORDER BY identity_id
            """).fetchall(), [("", identity, None, None, None, None) for identity in ("alpha", "beta")])

    def test_integrity_constraints_and_relay_native_shape_in_disposable_storage(self):
        migrations.migrate(self.path, self.backup)
        source_path = next((ROOT / "data/relay/development/sources").glob("d042-*"))
        content = source_path.read_bytes()
        with acquire(self.path) as db, db:
            db.executemany("INSERT INTO knowledge_products VALUES (?)", [("relay",), ("other",)])
            db.execute("INSERT INTO knowledge_sources VALUES ('relay','audit')")
            for version in ("D041", "D042"):
                raw = content if version == "D042" else next(source_path.parent.glob("d041-*")).read_bytes()
                db.execute("""
                    INSERT INTO knowledge_source_versions
                    (product_id,source_id,version_id,previous_version_id,content,content_sha256,
                     effective_at,effective_precision,recorded_at,metadata)
                    VALUES ('relay','audit',?,?,?,?, '2024-10-07','day',?,'{}')
                """, (version, "D041" if version == "D042" else None, raw, hashlib.sha256(raw).hexdigest(),
                      "2024-11-12" if version == "D042" else "2024-10-07"))
                db.execute("INSERT INTO knowledge_passages VALUES ('relay',?,?, 'line_range',7,7,?)",
                           (version + "#7", version, raw.decode().splitlines()[6]))
            db.execute("INSERT INTO knowledge_identities VALUES ('relay','entity','delegated')")
            db.execute("INSERT INTO knowledge_identities VALUES ('other','entity','only-other')")
            db.execute("INSERT INTO knowledge_identities VALUES ('relay','relation','scoped-replacement')")
            db.execute("INSERT INTO knowledge_identities VALUES ('relay','entity','manual')")
            attributes = {"chosen_direction": "Allow qualified operators"}
            scope = {"state": "restricted", "include": {"customer_segment": ["operators"], "platform": ["web"]}}
            db.execute("""
                INSERT INTO knowledge_revisions
                (product_id,category,identity_id,revision_id,entity_type,recorded_at,attributes,applicability,metadata)
                VALUES ('relay','entity','delegated','v1','decision','2024-08-01',?,?,'{}')
            """, (json.dumps(attributes), json.dumps(scope)))
            sql = """INSERT INTO knowledge_revisions
                     (product_id,category,identity_id,revision_id,predicate,subject_id,object_id,
                      effective_at,effective_end,effective_precision,recorded_at,applicability,metadata)
                     VALUES ('relay','relation','scoped-replacement','r1','SUPERSEDES','delegated',?,
                             '2024-07-15','open','day','2024-08-01',?,'{}')"""
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql, ("only-other", json.dumps(scope)))
            db.execute(sql, ("manual", json.dumps(scope)))
            db.execute("INSERT INTO knowledge_revision_evidence VALUES ('relay','entity','delegated','v1','D042#7')")
            db.execute("INSERT INTO knowledge_evidence_lineage VALUES ('relay','correction','correction','D042#7','D041#7','2024-11-12','{}')")
            db.execute("INSERT INTO knowledge_lineage_basis VALUES ('relay','correction','D042#7')")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(json.loads(db.execute("SELECT applicability FROM knowledge_revisions WHERE category='relation'").fetchone()[0]), scope)

    def test_preflight_and_backup_failure_leave_original_unchanged(self):
        with acquire(self.path) as connection, connection:
            connection.execute("PRAGMA user_version = 99")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Unsupported SQLite user_version"):
            migrations.migrate(self.path, self.backup)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.backup.exists())
        with acquire(self.path) as connection, connection:
            connection.execute("PRAGMA user_version = 0")
        before = self.path.read_bytes()
        with self.assertRaises(FileNotFoundError):
            migrations.migrate(self.path, self.root / "missing-directory" / "backup.sqlite3")
        self.assertEqual(self.path.read_bytes(), before)
        corrupt = self.root / "corrupt.sqlite3"
        corrupt.write_bytes(b"not sqlite")
        with self.assertRaises(sqlite3.DatabaseError):
            migrations.migrate(corrupt, self.backup)
        self.assertEqual(corrupt.read_bytes(), b"not sqlite")
        self.assertFalse(self.backup.exists())

    def test_rollback_before_marker_and_recovery(self):
        self.seed()
        before = self.path.read_bytes()
        original_backfill = projection.backfill
        for mode in ("exception", "constraint", "verification"):
            backup = self.root / (mode + ".sqlite3")
            def broken(connection):
                original_backfill(connection)
                if mode == "constraint":
                    connection.execute("INSERT INTO knowledge_projection (singleton,workspace_id,generation,projected_generation) VALUES (2,'invalid',0,0)")
                elif mode == "verification":
                    connection.execute("DELETE FROM knowledge_passages")
                    projection.verify_backfill(connection)
                else:
                    raise RuntimeError("Injected after population")
            with patch.object(projection, "backfill", broken):
                with self.assertRaises((RuntimeError, ValueError)):
                    migrations.migrate(self.path, backup)
            self.assertEqual(self.path.read_bytes(), before)
            restored = self.root / (mode + "-restored.sqlite3")
            migrations.restore(backup, restored)
            self.assertEqual(Store(restored).history(), self.store.history())
            with self.assertRaises(FileExistsError):
                migrations.restore(backup, restored)
            with acquire(restored) as connection:
                self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='schema_migrations'").fetchone())

    def test_interrupted_process_reopens_unmodified(self):
        self.seed()
        history = self.store.history()
        script = """
import os, sys
from productbrain import migrations, projection
original = projection.backfill
def interrupted(connection):
    original(connection)
    os._exit(71)
projection.backfill = interrupted
migrations.migrate(sys.argv[1], sys.argv[2])
"""
        result = subprocess.run([sys.executable, "-c", script, str(self.path), str(self.backup)],
                                capture_output=True)
        self.assertEqual(result.returncode, 71, result.stderr)
        self.assertEqual(Store(self.path).history(), history)
        with acquire(self.path) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='schema_migrations'").fetchone())
        self.assertEqual(Store(self.backup).history(), history)

    def test_benchmark_runs_against_migrated_equivalent(self):
        original = evaluate(Store(self.root / "baseline.sqlite3"))
        migrations.migrate(self.path, self.backup)
        result = evaluate(self.store)
        self.assertEqual(stable(original), stable(result))
