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
