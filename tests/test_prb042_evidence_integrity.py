"""Disposable evidence integrity regression for UX-14."""
import base64
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.evidence_api import action


class OriginalCitationRegression(unittest.TestCase):
    def test_authorized_same_name_correction_never_substituted_on_first_revision_damage(self):
        with TemporaryDirectory() as root:
            original = "Guest comment:\r\nNot permitted.\r\n".encode()
            corrected = "Guest comment:\nPermitted.\n".encode()

            def attach(raw, replaces=None):
                result = action(root, "add_evidence", {
                    "caption": "Guest policy.md",
                    "bytes": base64.b64encode(raw).decode("ascii"),
                    "replaces": replaces,
                })
                self.assertEqual(result["state"], "added")
                return result["reference"]

            def exact(reference):
                return action(root, "read_evidence", {
                    "reference": reference,
                    "start_line": 2,
                    "end_line": 2,
                    "include_prior": True,
                })

            before = attach(original)
            after = attach(corrected, before)
            self.assertNotEqual(before, after)
            self.assertEqual(base64.b64decode(exact(before)["passage"]["bytes"]), b"Not permitted.\r\n")
            self.assertEqual(exact(after)["passage"]["prior"], before)

            # Deliberately corrupt the disposable byte fixture, not a product database.
            with closing(sqlite3.connect(Path(root) / "evidence-v1.sqlite3")) as db, db:
                db.execute("UPDATE evidence_revisions SET raw=? WHERE revision=?", (
                    b"Guest comment:\r\nYes permitted.\r\n", before.removesuffix("#text"),
                ))
            self.assertEqual(exact(before), {"state": "damaged"})
            self.assertEqual(base64.b64decode(exact(after)["passage"]["bytes"]), b"Permitted.\n")

            with closing(sqlite3.connect(Path(root) / "evidence-v1.sqlite3")) as db, db:
                db.execute("DELETE FROM evidence_revisions WHERE revision=?", (before.removesuffix("#text"),))
            self.assertEqual(exact(before), {"state": "missing"})
