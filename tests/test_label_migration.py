"""Disposable schema-3 upgrade and migration-4 terminology lifecycle."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from productbrain import entity_lookup, identity_resolution, label_storage, migrations, review_v2, temporal
from productbrain.store import Store

EXAMPLES = Path(__file__).resolve().parents[1] / "contracts/examples"


class LabelMigrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "test.sqlite3"
        self.store = Store(self.path)
        self.ingest("before")
        with patch.dict(migrations.MIGRATIONS, {k: v for k, v in migrations.MIGRATIONS.items() if k < 4}, clear=True):
            migrations.migrate(self.path, self.root / "v2.sqlite3")
        self.session = review_v2.ReviewSession(self.path)

    def ingest(self, key):
        result = self.store.ingest([{"id": key, "title": "Approval", "kind": "fact", "synthetic": True,
                                    "date": None, "text": key, "entities": {key: "Approval"}, "edges": []}])
        self.assertEqual(result["imported"], 1)

    def apply(self, document, *, create):
        raw = json.dumps(document).encode()
        preview = self.session.preview(raw, create_product=create)
        ids = list(preview["dependencies"])
        return raw, ids, self.session.apply(raw, preview["preview_id"], ids, [], confirmed=True)

    def outcome(self, label, *, path=None, product="relay", **kwargs):
        with entity_lookup.snapshot(path or self.path, product) as reader:
            return identity_resolution.resolve(reader, label=label, **kwargs)

    def test_upgrade_review_rebuild_restore_and_replay(self):
        doc = json.loads((EXAMPLES / "proposal-v2-comprehensive.json").read_text())
        for item in doc["entity_revisions"]:
            if item["revision_id"] in ("delegated-v1", "delegated-v2", "manual-v1"):
                item["name"] = "Earlier rules" if item["revision_id"] == "delegated-v1" else "Approval rules"
                item["applicability"] = {"state": "universal"}
        raw, ids, receipt = self.apply(doc, create=True)
        other = json.loads((EXAMPLES / "proposal-v2-minimal.json").read_text())
        other.update(product_id="other", proposal_id="other-product")
        self.apply(other, create=True)
        self.ingest("stales-before-upgrade")
        backup = self.root / "schema3.sqlite3"
        self.assertEqual(migrations.migrate(self.path, backup)["projection_status"], "stale")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            self.outcome("Approval rules")

        update = json.loads((EXAMPLES / "proposal-v2-incremental.json").read_text())
        update.pop("sources")
        update.pop("base_revision")
        update["evidence_references"][0]["source"] = {
            "kind": "workspace", "id": "D028", "source_id": "D028", "product_id": "relay"}
        rev = update["entity_revisions"][0]
        rev["previous"]["id"] = "delegated-v2"
        rev.update(name="Verified approval", applicability={"state": "universal"},
                   effective={"precision": "day", "start": "2024-07-15", "end": "open"})
        pending = json.dumps(update).encode()
        preview = self.session.preview(pending)
        with patch.object(label_storage, "sync", side_effect=RuntimeError("injected write failure")):
            with self.assertRaisesRegex(RuntimeError, "injected write"):
                self.session.apply(pending, preview["preview_id"], list(preview["dependencies"]),
                                   [], confirmed=True)
        self.assertEqual(self.outcome("Verified approval").status, "no_candidate")
        _, _, latest = self.apply(update, create=False)
        self.assertGreater(latest["generation"], receipt["generation"])
        old_view = temporal.View("relay", date(2024, 12, 1), datetime.fromisoformat(receipt["applied_at"]),
                                 {"state": "universal"})
        new_view = temporal.View("relay", date(2024, 12, 1), datetime.max.replace(tzinfo=timezone.utc),
                                 {"state": "universal"})
        self.assertEqual(self.outcome("Verified approval", view=old_view).status, "no_candidate")
        self.assertEqual(self.outcome("Verified approval", view=new_view).candidates[0].match_basis,
                         "current_label")
        self.assertEqual(self.outcome("Earlier rules", view=new_view).candidates[0].match_basis,
                         "historical_label")
        # No-view exact text matching cannot confer revision authority.
        self.assertEqual(self.outcome("Approval rules").status, "multiple_candidates")
        self.assertEqual(self.outcome("Approval rules", limit=1).status, "incomplete")

        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(db.execute("SELECT count(*) FROM entity_alias_assertions").fetchone(), (0,))
            insert = """INSERT INTO entity_alias_assertions
                        (product_id,alias_id,identity_id,label,origin,evidence_id,reviewed_action_id,recorded_at)
                        VALUES ('relay',?,?,?,'source_explicit',?,'fixture-review',?)"""
            passage = receipt["evidence_ids"]["evidence-D028"]
            db.execute(insert, ("alias-a", "delegated-review", "AR", passage, latest["applied_at"]))
            db.execute(insert, ("alias-b", "manual-review", "AR", passage, latest["applied_at"]))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(insert, ("wrong", "no-entity", "AR", passage, latest["applied_at"]))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(insert.replace("'relay'", "'other'"),
                           ("wrong-evidence", other["entities"][0]["entity_id"], "AR", passage,
                            latest["applied_at"]))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute("UPDATE entity_alias_assertions SET label='rewrite' WHERE alias_id='alias-a'")

            label_storage.sync(db)
        self.assertEqual(self.outcome("ar", view=old_view).status, "no_candidate")
        matches = self.outcome("ar")
        self.assertEqual(matches.status, "multiple_candidates")
        self.assertEqual({row.alias_id for row in matches.candidates}, {"alias-a", "alias-b"})
        self.assertEqual({row.evidence_id for row in matches.candidates}, {passage})
        self.assertEqual(self.outcome("ar", product="").status, "no_candidate")
        self.ingest("after")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            self.outcome("ar")
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            label_storage.sync(db, rebuild=True)
        rev["revision_id"] = "refresh-only-revision"
        self.session.preview(json.dumps(dict(update, proposal_id="refresh-only")).encode())
        self.assertEqual(self.outcome("ar"), matches)
        restore = self.root / "recovered.sqlite3"
        saved = self.root / "schema4-backup.sqlite3"
        migrations._copy(self.path, saved)
        migrations.restore(saved, restore)
        self.assertEqual(self.outcome("ar", path=restore), matches)
        self.assertEqual(review_v2.ReviewSession(restore).receipt(raw, ids, []), receipt)
        self.assertEqual(self.session.receipt(raw, ids, []), receipt)
        reset = subprocess.run([sys.executable, "-m", "productbrain", "--db", str(self.path), "reset"],
                               capture_output=True, text=True)
        self.assertNotEqual(reset.returncode, 0)
        self.assertEqual(self.outcome("ar"), matches)
        for path in (self.path, restore, backup):
            with closing(migrations._open(path, "ro")) as db:
                migrations._check_integrity(db)

    def test_rollback_and_old_writer_invalidation(self):
        original_sync = label_storage.sync

        def fail_after_population(*args, **kwargs):
            original_sync(*args, **kwargs)
            raise RuntimeError("injected backfill failure")

        with patch.object(label_storage, "sync", side_effect=fail_after_population):
            with self.assertRaisesRegex(RuntimeError, "injected backfill"):
                migrations.migrate(self.path, self.root / "rollback-backup.sqlite3")
        with closing(migrations._open(self.path, "ro")) as db:
            self.assertFalse(label_storage.installed(db))
            self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone(), (3,))
        self.assertEqual(migrations.migrate(self.path, self.root / "good.sqlite3")["applied"], [4, 5])
        self.assertEqual(self.outcome("Approval", product="").status, "unique_label_candidate")
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("UPDATE knowledge_revisions SET metadata=metadata WHERE category='entity'")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            self.outcome("Approval", product="")
        migrations.migrate(self.path, self.root / "reindex.sqlite3")
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("UPDATE entity_label_index_state SET normalization_version='old'")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            self.outcome("Approval", product="")
        migrations.migrate(self.path, self.root / "normalization-backup.sqlite3")

        self.assertEqual(self.outcome("Approval", product="").status, "unique_label_candidate")
        reset = subprocess.run([sys.executable, "-m", "productbrain", "--db", str(self.path), "reset"],
                               capture_output=True, text=True)
        self.assertEqual(reset.returncode, 0, reset.stdout + reset.stderr)
        with closing(migrations._open(self.path, "ro")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM entity_revision_labels").fetchone(), (0,))
            migrations._check_integrity(db)

    def test_candidate_and_revision_limits_prevent_uniqueness(self):
        migrations.migrate(self.path, self.root / "bounded.sqlite3")
        doc = json.loads((EXAMPLES / "proposal-v2-minimal.json").read_text())
        entity = doc["entities"][0]
        entity["name"] = "One deep history"
        doc["entities"].extend(
            dict(entity, item_id=f"item-{i}", entity_id=f"common-{i}", name="Common alias-like label")
            for i in range(70)
        )
        doc["entity_revisions"] = [
            {"item_id": f"rev-{i}", "revision_id": f"rev-{i}", "entity_type": entity["type"],
             "entity": {"kind": "local", "id": entity["item_id"]}, "evidence": entity["evidence"]}
            for i in range(64)
        ]
        self.apply(doc, create=True)
        common = self.outcome("common alias-like label", entity_type="decision", limit=1)
        self.assertEqual(common.status, "incomplete")
        self.assertEqual(common.limits, ("candidate_rows",))
        self.assertEqual(common.candidates, ())
        view = temporal.View("relay", date(2024, 12, 1), date.max, {"state": "universal"})
        deep = self.outcome("one deep history", view=view)
        self.assertEqual(deep.status, "incomplete")
        self.assertEqual(deep.limits, ("revisions",))
        self.assertEqual(deep.candidates[0].temporal_status, "revision_limit")
