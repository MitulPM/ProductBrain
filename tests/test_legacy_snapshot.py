"""Legacy snapshot inventory never opens or updates the source database in SQLite."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from productbrain.legacy_snapshot import export_legacy_draft, inventory_snapshot
from productbrain.migrations import migrate, restore
from productbrain.proposals import jobs, review
from scripts.prepare_agent_demo import prepare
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

    def test_selected_exact_versions_export_open_cases_with_unchanged_passage(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            backup = base / "closed.sqlite3"
            text = "<literal> Gate ß and 日本語.\r\nPreserve this line.\r\n"
            Store(backup).ingest([row("d1", text=text, state="accepted"), row("d2"),
                                  row("not-decision", "observation")])
            snapshot = inventory_snapshot(backup)
            refs = {x["sourceId"]: x["versionId"] for x in snapshot["records"]}
            selected = [refs["d1"], refs["d2"]]
            before = source_files(backup)
            out = base / "draft.json"
            stale = "0" * 64
            with self.assertRaisesRegex(ValueError, "no longer matches"):
                export_legacy_draft(backup, stale, selected, out)
            self.assertFalse(out.exists())
            with self.assertRaisesRegex(ValueError, "not an explicit legacy decision"):
                export_legacy_draft(backup, snapshot["sourceSha256"], [refs["not-decision"]], out)
            self.assertFalse(out.exists())
            result = export_legacy_draft(backup, snapshot["sourceSha256"], selected, out)
            self.assertEqual(result["intent"], "not-approved")
            content = out.read_bytes()
            self.assertEqual(result["draftSha256"], sha256(content).hexdigest())
            draft = json.loads(content)
            self.assertEqual(draft["schemaVersion"], 11)
            first = draft["draft"]["cases"][0]
            self.assertEqual(first["outcome"], "")
            self.assertEqual(first["actor"], "")
            self.assertIn("not mapped", first["basis"]["note"])
            self.assertIn(refs["d1"], first["basis"]["note"])
            self.assertEqual(first["receipt"]["date"], "")
            self.assertEqual(first["timeline"]["effective"], "")
            self.assertEqual(first["citation"]["end"], 2)
            self.assertEqual(b64decode(first["timeline"]["source"]["bytes"]), text.encode())
            self.assertEqual(first["citation"]["digest"], sha256(text.encode()).hexdigest())
            with self.assertRaisesRegex(ValueError, "existing destination"):
                export_legacy_draft(backup, snapshot["sourceSha256"], selected, out)
            self.assertEqual(out.read_bytes(), content)
            again = base / "again.json"
            export_legacy_draft(backup, snapshot["sourceSha256"], selected, again)
            self.assertEqual(again.read_bytes(), content)
            self.assertEqual(source_files(backup), before)

    def test_recovery_keeps_exact_versions_receipts_and_original_bytes(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            legacy = root / "untouched.sqlite3"
            store = Store(legacy)
            store.ingest([row("historical-release", text="Exact legacy evidence.\r\n")])
            fixture = Path(__file__).resolve().parent.parent / "data" / "agent-demo"
            self.assertEqual(review(store, prepare(fixture))["status"], "ok")
            source_digest = source_files(legacy)

            def raw_tables(path):
                with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
                    return [db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                            for table in ("versions", "graph_proposal_jobs")]

            raw_before = raw_tables(legacy)
            receipts = jobs(store)
            self.assertTrue(receipts)
            plan = inventory_snapshot(legacy)
            version = next(item["versionId"] for item in plan["records"] if item.get("sourceId") == "historical-release")
            first = root / "first-draft.json"
            export_legacy_draft(legacy, plan["sourceSha256"], [version], first)
            copy = root / "candidate.sqlite3"
            backup = root / "before-migration.sqlite3"
            recovered = root / "recovered.sqlite3"
            restore(legacy, copy)
            self.assertEqual(migrate(copy, backup)["applied"], [1, 2, 3, 4, 5])
            self.assertEqual(raw_tables(copy), raw_before)
            self.assertEqual(source_files(legacy), source_digest)
            rollback_before = source_files(backup)
            restore(backup, recovered)
            self.assertEqual(raw_tables(recovered), raw_before)
            self.assertEqual(jobs(Store(recovered)), receipts)
            restored_plan = inventory_snapshot(recovered)
            self.assertIn(version, [x["versionId"] for x in restored_plan["records"]])
            second = root / "restored-draft.json"
            export_legacy_draft(recovered, restored_plan["sourceSha256"], [version], second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(source_files(backup), rollback_before)

            cancel = root / "cancel.json"
            with patch("productbrain.legacy_snapshot.os.link", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    export_legacy_draft(legacy, plan["sourceSha256"], [version], cancel)
            self.assertFalse(cancel.exists())
            self.assertFalse(list(root.glob(".productbrain-legacy-draft-*")))
            with patch("productbrain.legacy_snapshot.os.link", side_effect=OSError("injected publication failure")):
                with self.assertRaisesRegex(OSError, "injected"):
                    export_legacy_draft(legacy, plan["sourceSha256"], [version], cancel)
            self.assertFalse(cancel.exists())
            self.assertEqual(source_files(legacy), source_digest)
            self.assertEqual(source_files(backup), rollback_before)


if __name__ == "__main__":
    unittest.main()
