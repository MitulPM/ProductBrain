import unittest

from productbrain.identity_labels import comparison_key


class LabelNormalizationTests(unittest.TestCase):
    def test_whitespace_case_and_unicode_are_idempotent(self):
        for label in ("Quick Setup", " QUICK\t SETUP ", "quick  setup"):
            self.assertEqual(comparison_key(label), "quick setup")
        for label in ("Café", "Caf\u0065\u0301", "CAFÉ", "Straße", "İ"):
            key = comparison_key(label)
            self.assertEqual(comparison_key(key), key)
        self.assertEqual(comparison_key("Café"), comparison_key("Cafe\u0301"))

    def test_differences_not_equated(self):
        for label in ("Quick-Setup", "Quick_Setup", "Quick setups", "QS", "Quíck setup", "Express onboarding"):
            self.assertNotEqual(comparison_key(label), comparison_key("Quick Setup"))

    def test_invalid_labels_rejected(self):
        for label in ("", " \t", "\0", "a" * 257, "ß" * 256, None):
            with self.subTest(label=label), self.assertRaises(ValueError):
                comparison_key(label)


class CandidateProbeTests(unittest.TestCase):
    def test_reviewed_relay_label_cutoff_product_and_type(self):
        import json
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from benchmarks.scale.label_probe import CANDIDATES, CUTOFF, TYPED, probe
        from productbrain import migrations, review_v2
        from productbrain.store import Store

        example = Path(__file__).resolve().parents[1] / "contracts/examples/proposal-v2-comprehensive.json"
        doc = json.loads(example.read_text())
        root = next(row for row in doc["entities"] if row["entity_id"] == "delegated-review")
        renamed = next(row for row in doc["entity_revisions"] if row["revision_id"] == "delegated-v2")
        renamed["name"] = "Verified connector delegation"
        before = "2000-01-01T00:00:00+00:00"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.sqlite3"
            Store(path)
            migrations.migrate(path, path.with_suffix(".backup"))
            reviewer = review_v2.ReviewSession(path)
            for product in ("relay", "isolated"):
                doc.update(product_id=product, proposal_id=f"term-test-{product}")
                raw = json.dumps(doc).encode()
                preview = reviewer.preview(raw, create_product=True)
                reviewer.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)
            cache = path.with_suffix(".probe")
            with closing(migrations._open(path, "ro")) as source:
                probe(source, cache)
            with closing(sqlite3.connect(cache)) as db:
                historical = db.execute(CANDIDATES, (
                    "relay", comparison_key(root["name"]), CUTOFF, 10,
                )).fetchall()
                self.assertTrue(any(row[0:2] == ("delegated-review", "delegated-review") for row in historical))
                key = comparison_key(renamed["name"])
                self.assertEqual(db.execute(CANDIDATES, ("relay", key, before, 10)).fetchall(), [])
                self.assertEqual(db.execute(CANDIDATES, ("absent", key, CUTOFF, 10)).fetchall(), [])
                matches = db.execute(TYPED, ("isolated", key, renamed["entity_type"], CUTOFF, 10)).fetchall()
                self.assertEqual([(row[0], row[1], row[2]) for row in matches],
                                 [("delegated-review", "delegated-v2", renamed["name"])])
                self.assertEqual(db.execute(CANDIDATES, ("relay", comparison_key("DR"), CUTOFF, 10)).fetchall(), [])
