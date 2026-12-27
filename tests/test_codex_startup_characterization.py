import json
from pathlib import Path
import unittest
from scripts.smoke_codex_startup_characterization import summarize


class CharacterizationTest(unittest.TestCase):
    def test_fixed_only(self):
        root = Path("/private/synthetic")
        binary = Path("/runtime/codex")
        trace = b'[pid 14] openat(AT_FDCWD, "/private/synthetic/profile", O_RDONLY) = 3\nconnect(0x3, 0x0, 0x0) = -1\nopenat(3, "/unrelated/PRIVATE-SECRET", O_RDONLY) = -1\nUNKNOWN SECRET\n'
        result = summarize(trace, root, binary)
        self.assertEqual(result["call_categories"]["file"], 2)
        self.assertEqual(result["call_categories"]["network"], 1)
        self.assertEqual(result["call_categories"]["unparsed"], 1)
        self.assertEqual(result["first_path_classes"]["disposable"], 1)
        self.assertEqual(result["first_path_classes"]["other_absolute"], 1)
        self.assertNotIn("SECRET", json.dumps(result))
        self.assertNotIn("private", json.dumps(result))
