import json
from pathlib import Path
import tempfile
import unittest

from engine.python.skill_install import ASSETS, HOSTS, install


class ProjectSkillTests(unittest.TestCase):
    def test_project_preview_versioned_install_and_clean_uninstall(self):
        for host, prefix in HOSTS.items():
            with self.subTest(host=host), tempfile.TemporaryDirectory() as folder:
                project = Path(folder)
                legacy = project / prefix / "productbrain-graph"
                legacy.mkdir(parents=True)
                original = legacy / "SKILL.md"
                original.write_text("legacy graph instructions")
                settings = project / prefix.split("/")[0] / "settings.json"
                settings.write_text('{"unrelated":1}')
                preview = install("preview", host, folder)
                self.assertEqual(preview["legacy_unchanged"], [f"{prefix}/productbrain-graph"])
                self.assertEqual(len(preview["diff"]), len(ASSETS) + 1)
                self.assertFalse(preview["host_settings_changed"])
                self.assertTrue(all("--- /dev/null" in v for v in preview["diff"].values()))
                self.assertFalse((legacy.parent / "productbrain").exists())
                with self.assertRaisesRegex(ValueError, "preview again"):
                    install("install", host, folder, "old")
                outcome = install("install", host, folder, preview["confirmation"])
                self.assertEqual(outcome["receipt"]["version"], "1")
                settings.write_text('{"unrelated":2}')
                with self.assertRaisesRegex(ValueError, "already exists"):
                    install("install", host, folder, preview["confirmation"])
                result = install("uninstall", host, folder)
                self.assertEqual(result["state"], "uninstalled")
                self.assertEqual(settings.read_text(), '{"unrelated":2}')
                self.assertEqual(original.read_text(), "legacy graph instructions")

    def test_edited_configuration_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            args = ("codex", folder)
            preview = install("preview", *args)
            install("install", *args, preview["confirmation"])
            target = Path(folder) / ".agents/skills/productbrain"
            before = (target / "SKILL.md").read_bytes()
            reference = target / "references/read.md"
            reference.write_text("owner added a note")
            with self.assertRaisesRegex(ValueError, "skill files changed"):
                install("uninstall", *args)
            self.assertEqual((target / "SKILL.md").read_bytes(), before)
            self.assertEqual(reference.read_text(), "owner added a note")

    def test_project_specific_confirmation_and_links_refused(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            preview = install("preview", "codex", one)
            with self.assertRaisesRegex(ValueError, "preview again"):
                install("install", "codex", two, preview["confirmation"])
            (Path(one) / ".agents").symlink_to(two, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "linked paths"):
                install("preview", "codex", one)
            self.assertEqual(list(Path(two).iterdir()), [])

    def test_ship_every_reference_with_narrow_capability(self):
        with tempfile.TemporaryDirectory() as folder:
            args = ("codex", folder)
            install("install", *args, install("preview", *args)["confirmation"])
            target = Path(folder) / ".agents/skills/productbrain"
            main = (target / "SKILL.md").read_text()
            self.assertIn("name: productbrain\n", main)
            self.assertIn("CSS-only", main)
            self.assertIn("cannot grant access", main)
            linked = [word.split(")")[0] for word in main.split("](references/")[1:]]
            self.assertEqual({f"references/{name}" for name in linked}, set(ASSETS[1:]))
            self.assertTrue(all((target / "references" / name).is_file() for name in linked))
            saved = json.loads((target / ".productbrain-install.json").read_bytes())
            self.assertEqual(set(saved["files"]), set(ASSETS))
