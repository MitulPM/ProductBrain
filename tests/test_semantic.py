import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from productbrain.migrations import migrate
from productbrain.semantic import MODEL_DIR_ENV, MODEL_KEY, SemanticUnavailable, rank
from productbrain.store import Store


class StubEmbedder:
    model_id = "test-vector-adapter"
    model_revision = "test-1"
    model_key = f"{model_id}@{model_revision}"
    dimensions = 2

    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append(texts)
        return [[0, 2] if "Atlas" in text else [7, 0] for text in texts]


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "knowledge.sqlite3"
        self.store = Store(self.path)
        self.store.ingest([
            {"id": "atlas", "kind": "decision", "title": "Atlas launch", "synthetic": True,
             "date": "2025-01-01", "text": "Atlas was postponed.", "entities": {}, "edges": []},
            {"id": "aurora", "kind": "decision", "title": "Aurora launch", "synthetic": True,
             "date": "2025-01-01", "text": "Aurora was approved.", "entities": {}, "edges": []},
        ])
        self.rows = self.store.history()

    def migrate(self):
        migrate(self.path, self.path.with_suffix(".backup.sqlite3"))

    def test_missing_configuration_and_migration_are_explicit(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(SemanticUnavailable, MODEL_DIR_ENV):
                rank(self.path, self.rows, "Atlas")
        with self.assertRaisesRegex(SemanticUnavailable, "migration"):
            rank(self.path, self.rows, "Atlas", StubEmbedder())
        self.assertEqual(self.store.history(), self.rows)

    def test_exact_cosine_cached_and_repaired(self):
        self.migrate()
        stub = StubEmbedder()
        scores, first = rank(self.path, self.rows, "Atlas", stub)
        self.assertEqual(scores, {self.rows[0]["version_id"]: 1, self.rows[1]["version_id"]: 0})
        self.assertEqual((first["dimensions"], first["cache_hits"], first["cache_misses"]), (2, 0, 2))
        reopened = StubEmbedder()
        cached, second = rank(self.path, self.rows, "Atlas", reopened)
        self.assertEqual(cached, scores)
        self.assertEqual(reopened.calls, [["Atlas"]])
        self.assertEqual(second["cache_hits"], 2)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE embeddings SET vector = ? WHERE version_id = ?",
                               (b"bad cache", self.rows[0]["version_id"]))
        cached, repair = rank(self.path, self.rows, "Atlas", reopened)
        self.assertEqual(cached, scores)
        self.assertEqual(repair["cache_misses"], 1)
        _, rebuilt = rank(self.path, self.rows, "Atlas", reopened, rebuild=True)
        self.assertEqual(rebuilt["cache_misses"], 2)
        self.assertEqual(self.store.history(), self.rows)

    def test_cache_identity_separates_model_and_new_version(self):
        self.migrate()
        stub = StubEmbedder()
        rank(self.path, self.rows, "Atlas", stub)
        self.store.ingest([{**self.rows[0], "text": "Atlas was approved."}])
        _, new = rank(self.path, self.store.history(), "Atlas", stub)
        self.assertEqual((new["cache_hits"], new["cache_misses"]), (2, 1))
        stub.model_key = "second-model-key"
        _, second = rank(self.path, self.store.history(), "Atlas", stub)
        self.assertEqual((second["cache_hits"], second["cache_misses"]), (0, 3))

    @unittest.skipUnless(os.environ.get(MODEL_DIR_ENV), "requires the explicitly provisioned pinned MiniLM snapshot")
    def test_real_model_rank_and_warm_cache(self):
        self.migrate()
        self.store.ingest(json.loads(Path("data/reference.json").read_text(encoding="utf-8")))
        rows = self.store.history()
        with patch("socket.create_connection", side_effect=AssertionError("Network forbidden")):
            scores, meta = rank(self.path, rows, "Why was social sign-in deprioritized?")
            cached, warm = rank(self.path, rows, "Why was social sign-in deprioritized?")
        expected = next(row["version_id"] for row in rows if row["id"] == "login-deferral")
        self.assertIn(expected, sorted(scores, key=scores.get, reverse=True)[:3])
        self.assertEqual((meta["dimensions"], meta["model_key"], warm["cache_hits"]), (384, MODEL_KEY, len(rows)))
        self.assertEqual(cached, scores)
