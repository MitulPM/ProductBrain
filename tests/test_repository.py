from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.check_repository import ROOT, check, relative_target


class FoundationTests(unittest.TestCase):
    def test_foundation_has_no_broken_links_or_visual_assets(self):
        self.assertEqual(check(), [])

    def test_does_not_follow_links_outside_the_repository(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            root.mkdir()
            with self.assertRaises(ValueError):
                relative_target(root, "../outside.txt", root)
            self.assertIsNone(relative_target(root, "https://example.test", root))

    def test_legacy_application_is_absent_from_clean_tree(self):
        for path in ("decision-lab", "productbrain", "web", "data", "pyproject.toml"):
            self.assertFalse((ROOT / path).exists(), path)


if __name__ == "__main__":
    unittest.main()
