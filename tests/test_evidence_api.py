import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine.python.evidence_api import action


def packet(raw, caption="Policy.md", prior=None):
    return {"caption": caption, "bytes": base64.b64encode(raw).decode("ascii"), "replaces": prior}


class DesktopEvidenceAction(unittest.TestCase):
    def test_exact_old_passage_after_explicit_replacement(self):
        with TemporaryDirectory() as root:
            original = "Note\r\nOnly paid editors keep access. ₹\r\n".encode()
            first = action(root, "add_evidence", packet(original))
            self.assertEqual(first["state"], "added")
            newer = action(root, "add_evidence", packet(b"Note\nGuests may comment", prior=first["reference"]))
            self.assertNotEqual(first["reference"], newer["reference"])
            get = {"reference": first["reference"], "start_line": 2, "end_line": 2}
            old = action(root, "read_evidence", get)
            self.assertEqual(old["state"], "passage")
            self.assertEqual(base64.b64decode(old["passage"]["bytes"]),
                             "Only paid editors keep access. ₹\r\n".encode())
            self.assertEqual(action(root, "read_evidence", {**get, "end_line": 3}),
                             {"state": "invalid_locator"})
            self.assertEqual(action(root, "read_evidence", {**get, "reference": "unavailable#text"}),
                             {"state": "missing"})

    def test_rejects_path_like_label_without_reading_or_creating_store(self):
        with TemporaryDirectory() as root:
            self.assertEqual(action(root, "add_evidence", packet(b"content", caption="folder/Policy.md")),
                             {"state": "invalid"})
            self.assertEqual(list(Path(root).iterdir()), [])

class ExplicitRevisionLinkTests(unittest.TestCase):
    def test_same_name_is_not_lineage_and_linked_old_bytes_remain_exact(self):
        import base64
        from tempfile import TemporaryDirectory
        from engine.python.evidence_api import action
        with TemporaryDirectory() as root:
            def add(text, prior=None):
                return action(root,"add_evidence",{"caption":"Policy.md",
                              "bytes":base64.b64encode(text).decode(), "replaces":prior})["reference"]
            def view(revision, flag=True):
                query = {"reference":revision,"start_line":None,"end_line":None}
                if flag:
                    query["include_prior"] = True
                return action(root,"read_evidence",query)["passage"]
            before = add(b"Count: 14\r\n")
            unrelated = add(b"Count: 14\r\n")
            after = add(b"Count: 12\r\n", before)
            self.assertNotEqual(before, unrelated)
            self.assertIsNone(view(unrelated)["prior"])
            self.assertEqual(view(after)["prior"],before)
            self.assertNotIn("prior",view(after,False))
            self.assertEqual(base64.b64decode(view(before)["bytes"]),b"Count: 14\r\n")


class ReadOnlyEvidenceTests(unittest.TestCase):
    @staticmethod
    def read(root, reference="not-here#text"):
        return action(root, "read_evidence", {"reference": reference, "start_line": None,
                                              "end_line": None, "include_prior": True})

    def test_uninitialized_stores_and_legacy_identity_are_never_seeded(self):
        import sqlite3
        from contextlib import closing
        from engine.python.draft_store import DraftStore

        with TemporaryDirectory() as root:
            root = Path(root)
            self.assertEqual(self.read(root), {"state": "missing"})
            self.assertEqual(list(root.iterdir()), [])
            evidence = root / "evidence-v1.sqlite3"
            drafts = root / "drafts-v1.sqlite3"
            evidence.touch()
            self.assertEqual(self.read(root), {"state": "missing"})
            self.assertFalse(drafts.exists())
            drafts.touch()
            self.assertEqual(self.read(root), {"state": "missing"})
            self.assertEqual(drafts.read_bytes(), b"")
            with closing(DraftStore(drafts)):
                had_schema_without_identity = drafts.read_bytes()
            self.assertEqual(self.read(root), {"state": "missing"})
            self.assertEqual(drafts.read_bytes(), had_schema_without_identity)
            self.assertEqual(evidence.read_bytes(), b"")
            with closing(DraftStore(drafts)) as store:
                store.initial()
            self.assertEqual(self.read(root), {"state": "missing"})
            self.assertEqual(evidence.read_bytes(), b"")
            with closing(sqlite3.connect(drafts)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))

    def test_legacy_links_unknown_wrong_scope_hidden_and_corruption_damaged(self):
        import sqlite3
        from contextlib import closing

        with TemporaryDirectory() as root:
            root = Path(root)
            evidence, drafts = root / "evidence-v1.sqlite3", root / "drafts-v1.sqlite3"
            raw = "Pagar ₹\r\nKeep access.\r\n".encode()
            prior = action(root, "add_evidence", packet(b"Earlier\r\n"))["reference"]
            reference = action(root, "add_evidence", packet(raw, prior=prior))["reference"]
            with closing(sqlite3.connect(evidence, isolation_level=None)) as db:
                db.execute("DROP TABLE explicit_evidence_revisions")
            before = evidence.read_bytes(), drafts.read_bytes()
            result = self.read(root, reference)["passage"]
            self.assertIsNone(result["prior"])
            self.assertEqual(base64.b64decode(result["bytes"]), raw)
            self.assertEqual(before, (evidence.read_bytes(), drafts.read_bytes()))
            with closing(sqlite3.connect(evidence, isolation_level=None)) as db:
                db.execute("UPDATE evidence_revisions SET product=?,raw=? WHERE revision=?",
                           ("a" * 32, b"corrupt", reference.split("#")[0]))
                self.assertEqual(self.read(root, reference), {"state": "missing"})
                db.execute("UPDATE evidence_revisions SET product=(SELECT product FROM evidence_revisions "
                           "WHERE revision=?) WHERE revision=?", (prior.split("#")[0], reference.split("#")[0]))
            self.assertEqual(self.read(root, reference), {"state": "damaged"})

    def test_symlink_private_inputs_stay_unavailable(self):
        with TemporaryDirectory() as root:
            workspace = Path(root) / "workspace"
            workspace.mkdir()
            backing = Path(root) / "backing"
            backing.write_bytes(b"Do not open.")
            evidence = workspace / "evidence-v1.sqlite3"
            drafts = workspace / "drafts-v1.sqlite3"
            evidence.symlink_to(backing)
            self.assertEqual(self.read(workspace), {"state": "unavailable"})
            self.assertFalse(drafts.exists())
            evidence.unlink()
            evidence.touch()
            drafts.symlink_to(backing)
            self.assertEqual(self.read(workspace), {"state": "unavailable"})
            self.assertEqual(backing.read_bytes(), b"Do not open.")
            self.assertEqual(evidence.read_bytes(), b"")

    def test_descriptor_path_sees_committed_wal_while_write_lock_is_held(self):
        import os
        import sqlite3
        import sys
        from contextlib import closing

        if sys.platform != "linux":
            self.skipTest("Linux owner uses a /proc file descriptor")
        with TemporaryDirectory(prefix="evidence % ? café ") as root:
            root = Path(root)
            first = action(root, "add_evidence", packet(b"Old evidence\r\n"))["reference"]
            with closing(sqlite3.connect(root / "evidence-v1.sqlite3", isolation_level=None)) as evidence, \
                 closing(sqlite3.connect(root / "drafts-v1.sqlite3", isolation_level=None)) as drafts:
                self.assertEqual(evidence.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                changed = action(root, "add_evidence", packet(b"Committed WAL evidence\r\n", prior=first))["reference"]
                evidence.execute("BEGIN IMMEDIATE")
                drafts.execute("BEGIN IMMEDIATE")
                handle = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
                try:
                    result = self.read(f"/proc/self/fd/{handle}", changed)
                finally:
                    os.close(handle)
                self.assertEqual(result["state"], "passage")
                self.assertEqual(result["passage"]["prior"], first)
                self.assertEqual(base64.b64decode(result["passage"]["bytes"]), b"Committed WAL evidence\r\n")

    def test_cold_wal_reads_keep_product_db_bytes_even_if_sidecars_appear(self):
        import sqlite3
        from contextlib import closing

        with TemporaryDirectory() as root:
            root = Path(root)
            reference = action(root, "add_evidence", packet(b"Original\r\n"))["reference"]
            evidence = root / "evidence-v1.sqlite3"
            drafts = root / "drafts-v1.sqlite3"
            with closing(sqlite3.connect(evidence, isolation_level=None)) as db:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            before = evidence.read_bytes(), drafts.read_bytes()
            self.assertEqual(base64.b64decode(self.read(root, reference)["passage"]["bytes"]), b"Original\r\n")
            self.assertEqual(before, (evidence.read_bytes(), drafts.read_bytes()))
            # SQLite can create local coordination files for mode=ro WAL access.
            self.assertTrue({path.name for path in root.iterdir()} <= {
                evidence.name, drafts.name, evidence.name + "-wal", evidence.name + "-shm",
            })

    def test_hot_rollback_journal_is_not_recovered_by_read(self):
        import sqlite3
        import subprocess
        import sys

        with TemporaryDirectory() as root:
            root = Path(root)
            reference = action(root, "add_evidence", packet(b"Original\r\n"))["reference"]
            evidence = root / "evidence-v1.sqlite3"
            journal = root / "evidence-v1.sqlite3-journal"
            child = subprocess.run([sys.executable, "-B", "-c", """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("PRAGMA cache_size=5")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE evidence_revisions SET raw=zeroblob(500000)")
os._exit(37)
""", str(evidence)], check=False, timeout=10)
            self.assertEqual(child.returncode, 37)
            staged = evidence.read_bytes(), journal.read_bytes()
            self.assertEqual(staged[1][:8].hex(), "d9d505f920a163d7")
            self.assertEqual(self.read(root, reference), {"state": "unavailable"})
            self.assertEqual(staged, (evidence.read_bytes(), journal.read_bytes()))
            # An explicit write remains distinct and can do SQLite's normal recovery.
            self.assertEqual(action(root, "add_evidence", packet(b"New content."))["state"], "added")
            self.assertEqual(base64.b64decode(self.read(root, reference)["passage"]["bytes"]), b"Original\r\n")
