from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action
from engine.python.draft_store import DraftStore


A = {"id": "a" * 32, "name": "Guests", "condition": "Only invited", "outcome": "May comment\r\n"}
B = {"id": "b" * 32, "name": "Paid editors", "condition": "Paid", "outcome": None}
BODY = {"title": "Guest permissions", "active_case": B["id"], "cases": [B, A]}
REQUEST = {"product": "c" * 32, "draft": "d" * 32, "revision": 1, "receipt": "e" * 32, "case_id": A["id"]}


class SavedCaseQuery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="saved ? % café ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "drafts-v1.sqlite3"

    def read(self, value):
        return action(self.root, "read_draft", value)

    def save(self, revision, body=BODY):
        response = action(self.root, "save_draft", {"revision": revision, "body": body})
        self.assertEqual(response.pop("state"), "saved")
        return {**response, "case_id": A["id"]}

    def test_empty_queries_do_not_initialize_then_null_keeps_normal_default(self):
        self.assertEqual(self.read(REQUEST), {"state": "unavailable"})
        self.assertFalse(self.db.exists())
        self.assertEqual(self.read({"revision": 1}), {"state": "invalid"})
        self.assertFalse(self.db.exists())
        self.db.touch()
        self.assertEqual(self.read(REQUEST), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), b"")
        with closing(DraftStore(self.db)):
            before = self.db.read_bytes()
        self.assertEqual(self.read(REQUEST), {"state": "stale"})
        self.assertEqual(self.db.read_bytes(), before)
        opening = self.read(None)
        self.assertEqual(opening["state"], "draft")
        self.assertEqual(opening["record"]["revision"], 0)
        self.assertIsNone(opening["record"]["receipt"])
        self.assertEqual(self.read(None), opening)

    def test_exact_selected_case_and_no_stale_or_foreign_scope(self):
        request = self.save(0)
        result = self.read(request)
        self.assertEqual(result, {"state": "saved_case", "record": {
            **{k: v for k, v in request.items() if k != "case_id"}, "title": BODY["title"], "case": A,
        }})
        self.assertEqual(self.read(request), result)
        for key in ("product", "draft", "receipt", "case_id"):
            self.assertEqual(self.read({**request, key: "0" * 32}), {"state": "stale"})
        self.assertEqual(self.read({**request, "revision": True}), {"state": "invalid"})
        self.assertEqual(self.read({**request, "workspace": str(self.root)}), {"state": "invalid"})
        changed = self.save(1, {**BODY, "cases": [B]})
        self.assertEqual(self.read(request), {"state": "stale"})
        self.assertEqual(self.read(changed), {"state": "stale"})
        self.assertEqual(self.read({**changed, "case_id": B["id"]})["record"]["case"], B)

    def test_reserved_writer_and_committed_wal_do_not_change_store(self):
        first = self.save(0)
        with closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            second = self.save(1)
            conn.execute("BEGIN IMMEDIATE")
            files = [self.db, self.db.with_suffix(".sqlite3-wal")]
            before = [file.read_bytes() for file in files]
            self.assertEqual(self.read(first), {"state": "stale"})
            self.assertEqual(self.read(second)["record"]["revision"], 2)
            self.assertEqual([file.read_bytes() for file in files], before)

    def test_corrupt_current_body_and_disappeared_store_never_initialize(self):
        request = self.save(0)
        with closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("UPDATE draft_revisions SET body='not json'")
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.db.unlink()
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(list(self.root.iterdir()), [])
        outside = self.root / "untouched"
        outside.write_bytes(b"Not a workspace")
        self.db.symlink_to(outside)
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(outside.read_bytes(), b"Not a workspace")

    def test_latest_saved_only_reads_exact_active_head_after_stale_review(self):
        first = self.save(0)
        second_body = {**BODY, "title": "Current saved title", "cases": [B]}
        second = self.save(1, second_body)
        request = {"product": first["product"], "draft": first["draft"], "mode": "latest_saved"}
        self.assertEqual(self.read(first), {"state": "stale"})
        expected = {"state": "draft", "record": {
            **{key: value for key, value in second.items() if key != "case_id"}, "body": second_body,
        }}
        before = self.db.read_bytes()
        self.assertEqual(self.read(request), expected)
        self.assertEqual(self.read(request), expected)
        for key in ("product", "draft"):
            self.assertEqual(self.read({**request, key: "0" * 32}), {"state": "unavailable"})
        for extra in ({"revision": 1}, {"workspace": str(self.root)}, {"mode": "latest"}, {"mode": None},
                      {"product": "invalid"}, {"draft": []}):
            self.assertEqual(self.read({**request, **extra}), {"state": "invalid"})
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.read(None), expected)

    def test_latest_saved_unavailable_never_seeds_or_repairs_storage(self):
        request = {"product": REQUEST["product"], "draft": REQUEST["draft"], "mode": "latest_saved"}
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertFalse(self.db.exists())
        self.db.touch()
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), b"")
        first = self.read(None)["record"]
        request |= {key: first[key] for key in ("product", "draft")}
        before = self.db.read_bytes()
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), before)
        self.save(0)
        with closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("UPDATE draft_revisions SET receipt='bad'")
        damaged = self.db.read_bytes()
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), damaged)
        with closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("UPDATE draft_heads SET revision=99")
        broken = self.db.read_bytes()
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), broken)
        self.db.write_bytes(b"Not SQLite")
        self.assertEqual(self.read(request), {"state": "unavailable"})
        self.assertEqual(self.db.read_bytes(), b"Not SQLite")
