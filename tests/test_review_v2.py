"""Reviewed v2 lifecycle on disposable SQLite files."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from productbrain import entity_lookup, migrations, projection, proposals, review_storage, review_v2
from productbrain.store import Store
from scripts.prepare_agent_demo import prepare

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "contracts/examples"


def sample(kind="minimal"):
    return (EXAMPLES / f"proposal-v2-{kind}.json").read_bytes()


def packed(doc):
    return json.dumps(doc).encode()


class ReviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "workspace.sqlite3"
        self.store = Store(self.path)

    def db(self, path=None):
        return closing(sqlite3.connect(path or self.path))

    def migrate(self):
        return migrations.migrate(self.path, self.root / "before.sqlite3")

    def authority(self, path=None):
        with self.db(path) as db:
            return review_storage.authority(db)

    def apply(self, raw, *, create=True):
        session = review_v2.ReviewSession(self.path)
        preview = session.preview(raw, create_product=create)
        return session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)

    def test_real_migration_2_upgrade_backup_and_legacy_reset(self):
        self.store.ingest(json.loads((ROOT / "data/reference.json").read_text()))
        with patch.dict(migrations.MIGRATIONS, {1: migrations.MIGRATIONS[1], 2: migrations.MIGRATIONS[2]}, clear=True):
            self.assertEqual(migrations.migrate(self.path, self.root / "before-v2.sqlite3")["applied"], [1, 2])
        checksum = "3b1b33399f120cfff58f4500d7ab9c54fe776ba7b13f4708eb39682376566446"
        self.assertEqual(hashlib.sha256(migrations.MIGRATIONS[2].encode()).hexdigest(), checksum)
        self.assertEqual(self.migrate()["applied"], [3, 4, 5])
        before = self.authority()
        restored = self.root / "restored.sqlite3"
        migrations.restore(self.root / "before.sqlite3", restored)
        self.assertEqual(Store(restored).history(), self.store.history())
        self.assertEqual(json.loads(subprocess.check_output(
            [sys.executable, "-m", "productbrain", "--db", str(self.path), "reset"])), {"status": "reset"})
        self.assertEqual(self.store.history(), [])
        self.assertGreater(self.authority()[2], before[2])

    def test_relay_comprehensive_and_incremental_native_persistence(self):
        self.assertEqual(self.migrate()["applied"], [1, 2, 3, 4, 5])
        receipt = self.apply(sample("comprehensive"))
        self.assertEqual(receipt["generation"], 1)
        with self.db() as db:
            articles = db.execute("SELECT version_id, content FROM knowledge_source_versions WHERE product_id='relay'").fetchall()
            self.assertEqual(len(articles), len(set(version for version, _ in articles)))
            self.assertTrue(all(isinstance(content, bytes) for _, content in articles))
            scope, effective, recorded = db.execute("""
              SELECT applicability, effective_at, recorded_at FROM knowledge_revisions WHERE predicate='SUPERSEDES'
            """).fetchone()
            self.assertEqual(json.loads(scope)["include"]["customer_segment"], ["operators"])
            self.assertEqual(effective, "2024-07-15")
            self.assertEqual(recorded, receipt["applied_at"])
            attrs = db.execute("SELECT attributes FROM knowledge_revisions WHERE revision_id='bundles-v1'").fetchone()[0]
            self.assertEqual(json.loads(attrs), {"effort": {"kind": "unknown"}})
            self.assertEqual({r[0] for r in db.execute("SELECT kind FROM knowledge_evidence_lineage")},
                             {"correction", "repeated", "unknown"})
        update = json.loads(sample("incremental"))
        update["base_revision"] = "1"
        update.pop("sources")
        passage = receipt["evidence_ids"]["evidence-D028"]
        locator = update["evidence_references"][0]
        locator["source"] = {"kind": "workspace", "id": "D028", "source_id": "D028", "product_id": "relay"}
        update["entity_revisions"][0]["previous"]["id"] = "delegated-v2"
        self.assertEqual(self.apply(packed(update), create=False)["generation"], 2)
        with self.db() as db:
            self.assertEqual(db.execute("""SELECT evidence_id FROM knowledge_revision_evidence
                             WHERE revision_id='next-eligible-rule'""").fetchone(), (passage,))
            self.assertEqual(db.execute("""SELECT previous_revision_id FROM knowledge_revisions
                             WHERE revision_id='next-eligible-rule'""").fetchone(), ("delegated-v2",))

    def test_integrated_legacy_dependency_refresh_mixed_reset_restore_and_replay(self):
        self.assertEqual(proposals.review(self.store, prepare(ROOT / "data/agent-demo"))["status"], "ok")
        through_3 = {version: sql for version, sql in migrations.MIGRATIONS.items() if version < 4}
        with patch.dict(migrations.MIGRATIONS, through_3, clear=True):
            self.migrate()
        with self.db() as db:
            identity, version = db.execute("""SELECT identity_id,legacy_version_id FROM knowledge_revisions
                    WHERE category='entity' AND entity_type='decision' ORDER BY identity_id LIMIT 1""").fetchone()
        old = self.store.source(version)
        doc = json.loads(sample("minimal"))
        doc["product_id"] = "fictional-workspace"
        doc.pop("sources")
        item = doc["evidence_references"][0]
        item.pop("quote_sha256")
        item.update(quote=old["text"], locator={"kind": "$.text"},
                    source={"kind": "workspace", "id": version, "source_id": old["id"], "product_id": doc["product_id"]})
        doc["entity_revisions"] = [{"item_id": "native-revision", "revision_id": "rev-new", "entity_type": "decision",
            "entity": {"kind": "workspace", "id": identity, "entity_type": "decision", "product_id": doc["product_id"]},
            "previous": {"kind": "workspace", "id": version, "product_id": doc["product_id"]},
            "attributes": {"chosen_direction": "Preserve historical wording"}, "evidence": [item["item_id"]]}]
        doc["relations"] = [{"item_id": "new-link", "relation_id": "new-link", "predicate": "RELATES_TO",
            "subject": {"kind": "local", "id": doc["entities"][0]["item_id"]},
            "object": doc["entity_revisions"][0]["entity"], "epistemic_status": "inferred",
            "evidence": [item["item_id"]]}]
        doc["lineage"] = [{"item_id": "same-passage", "kind": "same_revision",
                           "subject": item["item_id"], "related": item["item_id"]}]
        raw = packed(doc)
        schema3_before = self.root / "schema3-before.sqlite3"
        migrations.restore(self.path, schema3_before)
        receipt = self.apply(raw, create=False)
        with self.assertRaisesRegex(ValueError, "No matching committed receipt"):
            review_v2.ReviewSession(schema3_before).receipt(raw, receipt["accepted_ids"], [])
        self.assertEqual(receipt["evidence_ids"][item["item_id"]], version + "#text")
        self.assertEqual(migrations.migrate(self.path, self.root / "pre-labels.sqlite3")["applied"], [4, 5])
        with entity_lookup.snapshot(self.path, doc["product_id"]) as reader:
            self.assertEqual(reader.identity(identity).identity_id, identity)
            legacy = reader.revision(identity, version)
            native = reader.revision(identity, "rev-new")
            self.assertEqual(legacy.legacy_version_id, version)
            self.assertEqual(native.previous_revision_id, legacy.revision_id)
            self.assertEqual(native.attributes["chosen_direction"], "Preserve historical wording")
            self.assertEqual(reader.evidence(identity, native.revision_id).records[0].evidence_id,
                             version + "#text")

        self.store.ingest(json.loads((ROOT / "data/reference.json").read_text()))
        followup = json.loads(sample())
        followup["proposal_id"] = "refresh-only-preview"
        session = review_v2.ReviewSession(self.path)
        generation = self.authority()[2]
        preview = session.preview(packed(followup), create_product=True)
        self.assertEqual(generation, self.authority()[2])
        with self.db() as db:
            self.assertEqual(projection.state(db)["status"], "current")
            self.assertEqual(db.execute("SELECT previous_revision_id FROM knowledge_revisions WHERE revision_id='rev-new'").fetchone(), (version,))
            self.assertEqual(db.execute("SELECT object_id FROM knowledge_revisions WHERE identity_id='new-link'").fetchone(), (identity,))
            self.assertEqual(db.execute("SELECT count(*) FROM knowledge_evidence_lineage").fetchone(), (1,))
            self.assertIn((version,), db.execute("SELECT version_id FROM native_legacy_dependencies").fetchall())
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaisesRegex(sqlite3.IntegrityError, "required by accepted native"):
                db.execute("DELETE FROM versions WHERE version_id=?", (version,))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute("UPDATE native_proposal_receipts SET digest='replaced'")
        rejected_reset = subprocess.run([sys.executable, "-m", "productbrain", "--db", str(self.path), "reset"],
                                        capture_output=True, text=True)
        self.assertNotEqual(rejected_reset.returncode, 0)
        self.assertIn("Reset refused", rejected_reset.stderr)
        self.assertEqual(self.authority()[2], generation)
        self.assertEqual(self.store.source(version), old)
        restored = self.root / "restored.sqlite3"
        migrations.restore(self.path, restored)
        self.assertEqual(self.authority(restored)[0], self.authority()[0])
        self.assertNotEqual(self.authority(restored)[1], self.authority()[1])
        self.assertEqual(self.authority(restored)[2], generation)
        session.path = restored
        with self.assertRaisesRegex(ValueError, "stale"):
            session.apply(packed(followup), preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)
        self.assertEqual(session.receipt(raw, receipt["accepted_ids"], []), receipt)
        old_view = self.root / "before-approval.sqlite3"
        migrations.restore(self.root / "before.sqlite3", old_view)
        with self.assertRaisesRegex(ValueError, "migration"):
            review_v2.ReviewSession(old_view).receipt(raw, receipt["accepted_ids"], [])
        with self.db(restored) as db:
            db.execute("BEGIN")
            self.assertEqual(projection.resolve_legacy(db, doc["product_id"], version + "#text")["quote"], old["text"])

    def test_exact_selection_and_concurrent_replay(self):
        self.migrate()
        raw = sample()
        session = review_v2.ReviewSession(self.path)
        preview = session.preview(raw, create_product=True)
        ids = list(preview["dependencies"])
        token = preview["preview_id"]
        for accepted, rejected in [(ids, []), ([], []), (ids + ["missing"], []), (ids + ids, [])]:
            with self.assertRaises(ValueError):
                session.apply(raw, token, accepted, rejected, confirmed=accepted != ids)
        with self.assertRaisesRegex(ValueError, "dependency"):
            session.apply(raw, token, [ids[-1]], ids[:-1], confirmed=True)
        with self.assertRaises(ValueError):
            session.apply(raw + b" ", token, ids, [], confirmed=True)
        with self.assertRaisesRegex(ValueError, "expired"):
            with patch.object(review_v2.time, "monotonic", return_value=float("inf")):
                session.apply(raw, token, ids, [], confirmed=True)
        with self.assertRaisesRegex(ValueError, "stale"):
            review_v2.ReviewSession(self.path).apply(raw, token, ids, [], confirmed=True)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: session.apply(raw, token, ids, [], confirmed=True), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.authority()[2], 1)
        self.assertEqual(review_v2.ReviewSession(self.path).receipt(raw, ids, []), results[0])
        with self.assertRaisesRegex(ValueError, "different committed"):
            session.apply(raw + b" ", token, ids, [], confirmed=True)

    def test_intervening_write_and_concurrent_distinct_preview(self):
        self.migrate()
        raw = sample()
        first = review_v2.ReviewSession(self.path)
        p = first.preview(raw, create_product=True)
        self.store.ingest(json.loads((ROOT / "data/reference.json").read_text()))
        with self.assertRaisesRegex(ValueError, "stale"):
            first.apply(raw, p["preview_id"], list(p["dependencies"]), [], confirmed=True)
        a, b = review_v2.ReviewSession(self.path), review_v2.ReviewSession(self.path)
        other = packed(json.loads(raw) | {"proposal_id": "another"})
        previews = [a.preview(raw, create_product=True), b.preview(other, create_product=True)]
        def apply(args):
            session, payload, plan = args
            try:
                session.apply(payload, plan["preview_id"], list(plan["dependencies"]), [], confirmed=True)
                return "committed"
            except ValueError as error:
                self.assertIn("stale", str(error))
                return "stale"
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sorted(workers.map(apply, zip((a, b), (raw, other), previews))), ["committed", "stale"])

    def test_rollback_at_native_write_and_receipt_boundaries(self):
        self.migrate()
        raw = sample("comprehensive")
        session = review_v2.ReviewSession(self.path)
        p = session.preview(raw, create_product=True)
        ids = list(p["dependencies"])
        for table, condition in (
            ("knowledge_source_versions", ""), ("knowledge_revisions", ""),
            ("knowledge_revisions", "WHEN NEW.category='relation'"),
            ("knowledge_evidence_lineage", ""), ("knowledge_projection", ""),
            ("native_proposal_receipts", ""),
        ):
            event = "UPDATE" if table == "knowledge_projection" else "INSERT"
            with self.db() as db, db:
                db.execute(f"CREATE TRIGGER fail_apply BEFORE {event} ON {table} {condition} BEGIN SELECT RAISE(ABORT,'fixture'); END")
            with self.assertRaises(sqlite3.IntegrityError):
                session.apply(raw, p["preview_id"], ids, [], confirmed=True)
            with self.db() as db, db:
                self.assertEqual(db.execute("SELECT count(*) FROM knowledge_revisions").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM native_proposal_receipts").fetchone(), (0,))
                db.execute("DROP TRIGGER fail_apply")
            self.assertEqual(self.authority()[2], 0)
        self.assertEqual(session.apply(raw, p["preview_id"], ids, [], confirmed=True)["generation"], 1)

    def test_partial_acceptance_and_unsupported_workspace_boundaries(self):
        self.migrate()
        session = review_v2.ReviewSession(self.path)
        raw = sample("comprehensive")
        preview = session.preview(raw, create_product=True)
        selected = ["source-D006", "evidence-D006", "entity-shorter-setup"]
        out = session.apply(raw, preview["preview_id"], selected, ["entity-operators"], confirmed=True)
        self.assertEqual(set(out["accepted_ids"]), set(selected))
        with self.db() as db:
            self.assertEqual(db.execute("SELECT identity_id FROM knowledge_identities").fetchall(), [("shorter-setup",)])
        raw = sample("incremental")
        with self.assertRaisesRegex(ValueError, "base_revision"):
            session.preview(raw)
        doc = json.loads(raw)
        doc.pop("base_revision")
        with self.assertRaisesRegex(ValueError, "Workspace entity"):
            session.preview(packed(doc))
        doc["entity_revisions"][0]["entity"]["product_id"] = "outside"
        with self.assertRaisesRegex(ValueError, "PRODUCT_BOUNDARY"):
            session.preview(packed(doc))

    @unittest.skipUnless(sys.platform != "win32", "terminal verification requires a POSIX pseudo-terminal")
    def test_cli_interactive_confirmation_and_receipt_recovery(self):
        self.migrate()
        from pty import openpty

        file = EXAMPLES / "proposal-v2-minimal.json"
        args = [sys.executable, "-m", "productbrain", "--db", str(self.path), "graph"]
        review = [*args, "review-v2", str(file), "--create-product"]
        denied = subprocess.run(review, input="APPLY\n", text=True, capture_output=True)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("interactive terminal", denied.stderr)
        ids = ["entity-operator-interview", "evidence-D030", "source-D030"]
        master, terminal = openpty()
        try:
            with subprocess.Popen(review, stdin=terminal, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                os.write(master, (" ".join(ids) + "\n\nAPPLY\n").encode())
                _, errors = child.communicate(timeout=10)
                self.assertEqual(child.returncode, 0, errors)
        finally:
            os.close(terminal)
            os.close(master)
        receipt = json.loads(subprocess.check_output([*args, "receipt-v2", str(file), "--accept", *ids]))
        self.assertEqual(receipt["accepted_ids"], sorted(ids))
        self.assertEqual(self.authority()[2], 1)

    def test_failed_migration_3_keeps_migration_2_and_backup(self):
        version2 = {version: migrations.MIGRATIONS[version] for version in (1, 2)}
        with patch.dict(migrations.MIGRATIONS, version2, clear=True):
            migrations.migrate(self.path, self.root / "pre-v2.sqlite3")
        verify = migrations._check_integrity
        def fail_after_ddl(db):
            verify(db)
            if review_storage.installed(db):
                raise ValueError("Injected migration 3 verification failure")
        backup = self.root / "failed-v3-backup.sqlite3"
        with patch.object(migrations, "_check_integrity", fail_after_ddl), self.assertRaisesRegex(ValueError, "Injected"):
            migrations.migrate(self.path, backup)
        for file in (self.path, backup):
            with self.db(file) as db:
                self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone(), (2,))
                self.assertFalse(review_storage.installed(db))

    def test_failed_restore_keeps_backup_and_destination_unpublished(self):
        self.migrate()
        before = self.path.read_bytes()
        destination = self.root / "restore.sqlite3"
        verify = migrations._check_integrity
        calls = 0
        def fail_rotation(db):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("Injected restored integrity failure")
            verify(db)
        with patch.object(migrations, "_check_integrity", fail_rotation), self.assertRaisesRegex(ValueError, "Injected"):
            migrations.restore(self.path, destination)
        self.assertFalse(destination.exists())
        self.assertEqual(self.path.read_bytes(), before)

    @unittest.skipUnless(sys.platform != "win32", "terminal verification requires a POSIX pseudo-terminal")
    def test_interactive_refusals_do_not_apply_knowledge(self):
        from pty import openpty
        import signal

        self.migrate()
        file = EXAMPLES / "proposal-v2-minimal.json"
        args = [sys.executable, "-m", "productbrain", "--db", str(self.path),
                "graph", "review-v2", str(file), "--create-product"]
        item_ids = "source-D030 evidence-D030 entity-operator-interview"
        for response, message in (
            (b"\n\nAPPLY\n", b"Select at least one item"),
            (b"unrecognized-item\n\nAPPLY\n", b"distinct reviewed item IDs"),
            (b"source-D030 source-D030\n\nAPPLY\n", b"distinct reviewed item IDs"),
            (b"entity-operator-interview\nsource-D030\nAPPLY\n", b"unapproved dependency"),
            (f"{item_ids}\n\nCANCEL\n".encode(), b"Review cancelled"),
            (b"\x04", b"Review cancelled"),
            (None, b"Review cancelled"),
        ):
            with self.subTest(response=response):
                master, terminal = openpty()
                try:
                    with subprocess.Popen(args, stdin=terminal, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                        while True:
                            line = child.stdout.readline()
                            self.assertTrue(line, "Preview ended before displaying the prompt")
                            if line == b"}\n":
                                break
                        if response is None:
                            self.assertEqual(child.stdout.read(len(b"Accepted item IDs (space separated): ")),
                                             b"Accepted item IDs (space separated): ")
                            child.send_signal(signal.SIGINT)
                        else:
                            os.write(master, response)
                        _, errors = child.communicate(timeout=10)
                        self.assertEqual(child.returncode, 1, errors)
                        self.assertIn(message, errors)
                        self.assertNotIn(b"Traceback", errors)
                finally:
                    os.close(terminal)
                    os.close(master)
                self.assertEqual(self.authority()[2], 0)
                with self.db() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM native_proposal_receipts").fetchone(), (0,))
