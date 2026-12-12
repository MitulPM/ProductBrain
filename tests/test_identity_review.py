"""Disposable identity lifecycle and loopback review boundary checks."""

import base64
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from productbrain import entity_lookup, identity_resolution, identity_review, identity_storage, label_storage, migrations, review_v2
from productbrain.store import Store
from productbrain.web import create_server

EXAMPLE = Path(__file__).resolve().parents[1] / "contracts/examples/proposal-v2-comprehensive.json"


class IdentityReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "test.sqlite3"
        self.store = Store(self.path)
        older = {v: sql for v, sql in migrations.MIGRATIONS.items() if v < 5}
        with patch.dict(migrations.MIGRATIONS, older, clear=True):
            migrations.migrate(self.path, self.root / "original.sqlite3")
        raw = EXAMPLE.read_bytes()
        session = review_v2.ReviewSession(self.path)
        preview = session.preview(raw, create_product=True)
        self.native = session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)
        self.assertEqual(migrations.migrate(self.path, self.root / "schema4.sqlite3")["applied"], [5])
        self.session = identity_review.IdentityReviewSession(self.path)

    def operation(self, key, kind="reconcile", **fields):
        return json.dumps(dict(version="identity-review/1", operation_id=key, kind=kind, product_id="relay",
                               identity_id="delegated-review", rationale="Synthetic review decision", **fields)).encode()

    def apply(self, raw):
        preview = self.session.preview(raw)
        return self.session.apply(raw, preview["preview_id"], confirmed=True)

    def generation(self):
        with closing(migrations._open(self.path, "ro")) as db:
            return db.execute("SELECT generation FROM knowledge_projection").fetchone()[0]

    def test_originals_receipts_and_append_only_withdrawal(self):
        with closing(migrations._open(self.path, "ro")) as db:
            before = db.execute("""SELECT identity_id,revision_id,attributes,subject_id,object_id,predicate
                FROM knowledge_revisions WHERE product_id='relay' ORDER BY category,identity_id,revision_id""").fetchall()
        outsider = json.loads((EXAMPLE.parent / "proposal-v2-minimal.json").read_bytes())
        outsider.update(product_id="separate",proposal_id="cross-product-test")
        outsider["entities"][0]["entity_id"] = "other-only"
        raw_outsider = json.dumps(outsider).encode()
        native = review_v2.ReviewSession(self.path)
        context = native.preview(raw_outsider, create_product=True)
        native.apply(raw_outsider, context["preview_id"], list(context["dependencies"]), [], confirmed=True)
        with self.assertRaisesRegex(ValueError, "same product"):
            self.session.preview(self.operation("cross-product", representative_id="other-only"))
        key = self.native["evidence_ids"]["evidence-D028"]
        alias = self.operation("alias", "add_alias", label="Quick review", origin="source_explicit", evidence_id=key)
        first = self.apply(alias)
        with entity_lookup.snapshot(self.path, "relay") as reader:
            matched = identity_resolution.resolve(reader, label="quick review")
            self.assertEqual(matched.candidates[0].evidence_id, key)
        raw = self.operation("association", representative_id="manual-review", evidence_id=key)
        preview = self.session.preview(raw)
        with self.assertRaisesRegex(ValueError, "confirmation"):
            self.session.apply(raw, preview["preview_id"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.session.apply(raw, preview["preview_id"], confirmed=True), range(2)))
        accepted = results[0]
        self.assertEqual(results[0], results[1])
        self.assertEqual(accepted["committed_generation"], first["committed_generation"] + 1)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.session.preview(self.operation("cycle", representative_id="delegated-review").replace(
                b'"identity_id": "delegated-review"', b'"identity_id": "manual-review"'))
        with self.assertRaisesRegex(ValueError, "same product"):
            self.session.preview(self.operation("missing", representative_id="not-found"))
        self.store.ingest([{"id":"legacy-after","title":"Legacy change","kind":"fact","synthetic":True,
                            "date":None,"text":"An unrelated recorded update","entities":{},"edges":[]}])
        with self.assertRaisesRegex(entity_lookup.LookupUnavailable, "stale_projection"):
            with entity_lookup.snapshot(self.path, "relay"):
                self.fail("Expected a stale projection")
        withdrawal = self.operation("withdraw", "withdraw_equivalence", reverses="association")
        self.session.preview(withdrawal)  # The supported review refresh is not itself a decision.
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            label_storage.sync(db, rebuild=True)
        with entity_lookup.snapshot(self.path, "relay") as reader:
            self.assertIsNone(identity_review.associations(reader, "delegated-review")["associations"][0]["withdrawn_by"])
            self.assertEqual(identity_resolution.resolve(reader, label="quick review").status, "unique_alias_candidate")
        self.apply(withdrawal)
        self.apply(self.operation("unalias", "withdraw_alias", reverses="alias"))
        with entity_lookup.snapshot(self.path, "relay") as reader:
            cutoff = datetime.fromisoformat(accepted["recorded_key"])
            self.assertIsNone(identity_review.associations(reader, "delegated-review",
                recorded_cutoff=cutoff)["associations"][0]["withdrawn_by"])
            self.assertEqual(identity_review.associations(reader, "delegated-review")["associations"][0]["withdrawn_by"], "withdraw")
            self.assertEqual(identity_resolution.resolve(reader, label="quick review").status, "no_candidate")
            self.assertEqual(identity_resolution.resolve(reader, label="quick review",
                recorded_cutoff=datetime.fromisoformat(first["recorded_key"])).status, "unique_alias_candidate")
            self.assertEqual(reader.revision("delegated-review", "delegated-v2").entity_type, "decision")
            original_refs = reader.evidence("delegated-review", "delegated-v2").records
            self.assertIn(key, [ref.evidence_id for ref in original_refs])
        with closing(migrations._open(self.path, "ro")) as db:
            after = db.execute("""SELECT identity_id,revision_id,attributes,subject_id,object_id,predicate
                FROM knowledge_revisions WHERE product_id='relay' ORDER BY category,identity_id,revision_id""").fetchall()
            self.assertEqual(before, after)
            migrations._check_integrity(db)
        saved = self.root / "backup.sqlite3"
        restored = self.root / "restore.sqlite3"
        migrations._copy(self.path, saved)
        migrations.restore(saved, restored)
        self.assertEqual(identity_review.IdentityReviewSession(restored).receipt(raw), accepted)
        self.assertEqual(self.session.receipt(raw), accepted)
        blocked = subprocess.run([sys.executable,"-m","productbrain","--db",str(self.path),"reset"],
                                 capture_output=True,text=True)
        self.assertNotEqual(blocked.returncode,0)
        self.assertIn("accepted identity decisions", blocked.stderr)
        self.assertEqual(self.session.receipt(raw), accepted)
        with self.assertRaisesRegex(ValueError, "different committed"):
            self.session.receipt(raw + b" ")

    def test_stale_restore_and_atomic_failure(self):
        raw = self.operation("first", "add_alias", label="Alias", origin="reviewed_assertion")
        preview = self.session.preview(raw)
        original = self.generation()
        with patch("productbrain.identity_review.label_storage.sync", side_effect=RuntimeError("inject")):
            with self.assertRaisesRegex(RuntimeError, "inject"):
                self.session.apply(raw, preview["preview_id"], confirmed=True)
        self.assertEqual(self.generation(), original)
        with self.assertRaisesRegex(ValueError, "No matching"):
            self.session.receipt(raw)
        restored = self.root / "restore.sqlite3"
        migrations.restore(self.path, restored)
        former = identity_review.IdentityReviewSession(restored)
        former.previews.update(self.session.previews)
        with self.assertRaisesRegex(ValueError, "stale"):
            former.apply(raw, preview["preview_id"], confirmed=True)
        self.store.ingest([{"id":"new","title":"New","kind":"fact","synthetic":True,"date":None,
                            "text":"New legacy data","entities":{},"edges":[]}])
        with self.assertRaisesRegex(ValueError, "stale"):
            self.session.apply(raw, preview["preview_id"], confirmed=True)
        self.apply(raw)
        with entity_lookup.snapshot(self.path, "relay") as reader:
            self.assertEqual(identity_resolution.resolve(reader, label="Alias").status, "unique_alias_candidate")

    def test_migration5_failure_keeps_schema4_backup(self):
        path = self.root / "failed.sqlite3"
        migrations.restore(self.root / "schema4.sqlite3", path)
        backup = self.root / "failed-backup.sqlite3"
        with patch.dict(migrations.MIGRATIONS, {5: identity_storage.SCHEMA + "\nINVALID SQL;\n"}):
            with self.assertRaises(sqlite3.Error):
                migrations.migrate(path, backup)
        for file in (path, backup):
            with closing(migrations._open(file, "ro")) as db:
                self.assertFalse(identity_storage.installed(db))
                migrations._check_integrity(db)

    def test_browser_review_cookie_scope_exact_approval_and_receipt(self):
        server = create_server(self.store)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"

        def request(path, body=None, headers=None):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("POST" if body is not None else "GET", path,
                             json.dumps(body) if body is not None else None, headers or {})
                response = conn.getresponse()
                data = response.read()
                cookie = response.getheader("Set-Cookie")
                return response.status, cookie, json.loads(data) if path.startswith("/api/") else data
            finally:
                conn.close()

        def cookie():
            return request("/jobs", headers={"Sec-Fetch-Site":"none"})[1].split(";")[0]

        # The existing HTML response provisions the local confirmation capability.
        headers = {"Cookie": cookie(), "Origin": origin, "Content-Type":"application/json",
                   "Sec-Fetch-Site":"same-origin", "X-ProductBrain-Review":"workbench"}

        def post(step, payload, override=None):
            return request("/api/v5/workbench/review/" + step, payload, override or headers)

        raw = self.operation("web-alias", "add_alias", label="Browser approved", origin="reviewed_assertion")
        payload = {"mode":"identity","file":base64.b64encode(raw).decode()}
        self.assertEqual(post("start",payload,headers | {"Origin":"https://example.org"})[0],403)
        initial = self.generation()
        status, _, preview = post("start",payload)
        self.assertEqual(status,200,preview)
        handle = preview["handle"]
        self.assertEqual(post("prepare",{"handle":handle},headers | {"Cookie":cookie()})[0],400)
        self.assertEqual(post("apply",{"handle":handle,"approved":True})[0],400)
        self.assertEqual(post("cancel",{"handle":handle})[0],200)
        self.assertEqual(self.generation(),initial)
        handle = post("start",payload)[2]["handle"]
        _, _, approval = post("prepare",{"handle":handle})
        apply = {"handle":handle,"challenge":approval["challenge"],"confirmation":approval["phrase"]}
        self.assertEqual(post("apply",apply | {"file":payload["file"]})[0],400)
        status, _, receipt = post("apply",apply)
        self.assertEqual(status,200,receipt)
        self.assertEqual(post("receipt",payload)[2],receipt)
        self.assertEqual(self.generation(), initial+1)

        native = json.loads((EXAMPLE.parent / "proposal-v2-minimal.json").read_bytes())
        native.update(product_id="browser-v2",proposal_id="review-exact-subset")
        entity = native["entities"][0]
        native["entities"].append(entity | {"item_id":"deferred-entity","entity_id":"deferred-identity"})
        raw_v2 = json.dumps(native).encode()
        payload = {"mode":"v2","file":base64.b64encode(raw_v2).decode()}
        status, _, v2 = post("start",payload | {"create_product":True})
        self.assertEqual(status,200,v2)
        self.assertEqual(post("prepare",{"handle":v2["handle"],"accepted_ids":[entity["item_id"]]})[0],400)
        selected = [entity["item_id"],native["sources"][0]["item_id"],native["evidence_references"][0]["item_id"]]
        status, _, approved = post("prepare",{"handle":v2["handle"],"accepted_ids":selected,
                                            "rejected_ids":["deferred-entity"]})
        self.assertEqual(status,200,approved)
        status, _, native_receipt = post("apply",{"handle":v2["handle"],"challenge":approved["challenge"],
                                                "confirmation":approved["phrase"]})
        self.assertEqual(status,200,native_receipt)
        with entity_lookup.snapshot(self.path, "browser-v2") as reader:
            self.assertIsNotNone(reader.identity(entity["entity_id"]))
            self.assertIsNone(reader.identity("deferred-identity"))
        self.assertEqual(post("receipt",payload | {"accepted_ids":selected,
                                                  "rejected_ids":["deferred-entity"]})[2],native_receipt)
