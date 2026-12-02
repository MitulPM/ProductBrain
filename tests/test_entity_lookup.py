"""Indexed reads against real disposable migration and review paths."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from productbrain import entity_lookup, migrations, review_v2, temporal
from productbrain.store import Store

EXAMPLES = Path(__file__).resolve().parents[1] / "contracts/examples"


class EntityLookupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "workspace.sqlite3"
        self.store = Store(self.path)

    def ingest(self, identity, text="synthetic"):
        self.assertEqual(self.store.ingest([{
            "id": identity, "title": "Same label", "kind": "fact", "synthetic": True,
            "date": "2024-01-01", "text": text, "entities": {identity: "Same label"}, "edges": [],
        }])["imported"], 1)

    def migrate(self):
        migrations.migrate(self.path, self.path.with_suffix(".backup"))

    def apply(self, doc):
        raw = json.dumps(doc).encode()
        session = review_v2.ReviewSession(self.path)
        preview = session.preview(raw, create_product=True)
        return session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)

    def test_scope_statuses_and_snapshot_isolation(self):
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "unsupported_schema"):
            with entity_lookup.snapshot(self.path, ""):
                self.fail("Unexpected reader")
        self.ingest("decision-not-typed")
        self.ingest("another")
        self.migrate()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
        with entity_lookup.snapshot(self.path, "") as reader:
            self.assertEqual(reader.identity("decision-not-typed").product_id, "")
            self.assertIsNotNone(reader.identity("another"))
            self.assertIsNone(reader.identity("missing"))
            rev = reader.history("decision-not-typed").records[0]
            self.assertIsNone(rev.entity_type)
            self.assertEqual(rev.name, "Same label")
            self.assertIsNone(reader.revision("another", rev.revision_id))
            pointer = reader.evidence("decision-not-typed", rev.revision_id).records[0]
            self.assertEqual(pointer.evidence_id, rev.revision_id + "#text")
            self.assertEqual(pointer.version_id, rev.legacy_version_id)
            self.assertFalse(hasattr(pointer, "quote"))
            self.ingest("new-after-snapshot")
            self.assertIsNone(reader.identity("new-after-snapshot"))
            self.assertIsNotNone(reader.revision("decision-not-typed", rev.revision_id))
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            with entity_lookup.snapshot(self.path, ""):
                self.fail("Unexpected reader")

    def test_exact_history_keyset_and_incomplete_projection(self):
        for index in range(65):
            self.ingest("many", f"source revision {index}")
        self.migrate()
        with entity_lookup.snapshot(self.path, "") as reader:
            first = reader.history("many", limit=50)
            rest = reader.history("many", limit=50, after=first.next_cursor)
            self.assertEqual((len(first.records), len(rest.records)), (50, 15))
            self.assertIsNone(rest.next_cursor)
            keys = [revision.revision_id for revision in first.records + rest.records]
            self.assertEqual(keys, sorted(set(keys)))
            self.assertEqual(reader.revision("many", keys[0]), first.records[0])
            with self.assertRaises(ValueError):
                reader.history("many", limit=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM knowledge_projection")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "incomplete_projection"):
            with entity_lookup.snapshot(self.path, ""):
                self.fail("Unexpected reader")

    def test_reviewed_product_collisions_and_temporal_authority(self):
        self.migrate()
        doc = json.loads((EXAMPLES / "proposal-v2-minimal.json").read_text())
        entity = doc["entities"][0]
        identity = entity["entity_id"]
        def bounds(start):
            return {"precision": "day", "start": start, "end": "open"}
        def revision(name, start):
            return {"item_id": name, "revision_id": name, "entity_type": entity["type"],
                    "entity": {"kind": "local", "id": entity["item_id"]},
                    "effective": bounds(start), "applicability": {"state": "universal"},
                    "evidence": entity["evidence"]}
        doc["entity_revisions"] = [revision("successor", "2024-02-01"), revision("competing", "2024-03-01")]
        second_evidence = dict(doc["evidence_references"][0])
        second_evidence.pop("quote_sha256")
        second_evidence.update(item_id="evidence-second", locator={
            "kind": "line_range", "start_line": 5, "end_line": 5,
        }, quote=doc["sources"][0]["content"].splitlines()[4])
        doc["evidence_references"].append(second_evidence)
        doc["entity_revisions"][0]["evidence"] = entity["evidence"] + ["evidence-second"]
        first = self.apply(doc)
        doc.update(product_id="separate", proposal_id="separate")
        doc["entities"][0]["name"] = "Separate product's label"
        doc["entity_revisions"] = [revision(f"many-{i}", "2024-02-01") for i in range(64)]
        self.apply(doc)
        def view(day, product="relay"):
            return temporal.View(product, date(2024, day, 15), date.max, {"state": "universal"})
        with entity_lookup.snapshot(self.path, "relay") as reader:
            self.assertIsNone(reader.identity("missing"))
            self.assertEqual(reader.current(identity, view(1)).status, "unknown")
            self.assertEqual(reader.current(identity, view(2)).revision.revision_id, "successor")
            self.assertEqual(reader.current(identity, view(3)).status, "ambiguous")
            self.assertEqual(reader.revision(identity, identity).entity_type, "observation")
            evidence_id = first["evidence_ids"][entity["evidence"][0]]
            page = reader.evidence(identity, "successor", limit=1)
            tail = reader.evidence(identity, "successor", limit=1, after=page.next_cursor)
            self.assertEqual({record.evidence_id for record in page.records + tail.records},
                             {evidence_id, first["evidence_ids"]["evidence-second"]})
            with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "invalid_product_scope"):
                reader.current(identity, view(1, "separate"))
        with entity_lookup.snapshot(self.path, "separate") as reader:
            self.assertEqual(reader.revision(identity, identity).name, "Separate product's label")
            self.assertIsNone(reader.revision(identity, "successor"))
            self.assertEqual(reader.current(identity, view(3, "separate")).status, "revision_limit")
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "invalid_product_scope"):
            with entity_lookup.snapshot(self.path, "absent"):
                self.fail("Unexpected reader")
