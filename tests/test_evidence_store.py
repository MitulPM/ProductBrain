from contextlib import closing
import sqlite3
import unittest

from engine.python.evidence_store import DamagedRevision, EvidenceStore, InvalidLocator, MissingRevision

PRODUCT = "1" * 32
SIBLING = "2" * 32
ORIGINAL = "Price\r\nOnly existing editors retain rights. ₹\r\nLast line".encode()
EDITED = "Price\r\nNew guests may comment. ₹\r\nLast line".encode()


class ImmutableEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.sources = EvidenceStore(self.db)

    def test_exact_source_survives_same_name_replacement(self):
        first = self.sources.ingest(PRODUCT, "Policy.md", ORIGINAL)
        changed = self.sources.ingest(PRODUCT, "Policy.md", EDITED, first)
        self.assertNotEqual(first, changed)
        old = self.sources.passage(PRODUCT, first, 2, 2)
        self.assertEqual(old["raw"], "Only existing editors retain rights. ₹\r\n".encode())
        self.assertEqual(self.sources.passage(PRODUCT, first)["raw"], ORIGINAL)
        self.assertEqual(old["source_id"], self.sources.passage(PRODUCT, changed)["source_id"])
        self.assertEqual(self.sources.ingest(PRODUCT, "Policy.md", EDITED, first), changed)

    def test_exact_line_range_and_missing_revision_fail_differently(self):
        first = self.sources.ingest(PRODUCT, "Policy.md", ORIGINAL)
        for bad in ((0, 1), (True, 2), (4, 4), (2, 1), (1, None)):
            with self.assertRaises(InvalidLocator):
                self.sources.passage(PRODUCT, first, *bad)
        with self.assertRaises(MissingRevision):
            self.sources.passage(SIBLING, first, 1, 1)
        with self.assertRaises(MissingRevision):
            self.sources.passage(PRODUCT, "noSuchRevision#text")
        with self.assertRaises(InvalidLocator):
            self.sources.passage(PRODUCT, first.replace("#text", "#latest"))

    def test_damaged_bytes_never_fall_back_to_another_version(self):
        first = self.sources.ingest(PRODUCT, "Policy.md", ORIGINAL)
        self.sources.ingest(PRODUCT, "Policy.md", EDITED, first)
        self.db.execute("UPDATE evidence_revisions SET raw=? WHERE revision=?",
                        (b"corrupt", first.removesuffix("#text")))
        with self.assertRaises(DamagedRevision):
            self.sources.passage(PRODUCT, first)

    def test_invalid_encoding_does_not_create_a_revision(self):
        with self.assertRaises(ValueError):
            self.sources.ingest(PRODUCT, "Policy.md", b"not utf8: \xff")
        self.assertEqual(self.db.execute("SELECT count(*) FROM evidence_revisions").fetchone(), (0,))

    def test_same_name_does_not_merge_different_logical_sources(self):
        a = self.sources.ingest(PRODUCT, "Policy.md", ORIGINAL)
        b = self.sources.ingest(PRODUCT, "Policy.md", ORIGINAL)
        self.assertNotEqual(self.sources.passage(PRODUCT, a)["source_id"],
                            self.sources.passage(PRODUCT, b)["source_id"])
