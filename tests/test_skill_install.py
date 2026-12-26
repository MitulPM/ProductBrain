import json
import os
import stat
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
                for directory in (legacy.parent.parent,legacy.parent,legacy):
                    directory.mkdir(mode=0o700)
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

    def test_same_path_replacement_and_existing_parent_replacement_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            parent=Path(folder);project=parent/"project";project.mkdir(mode=0o700)
            args=("codex",str(project))
            preview=install("preview",*args)
            project.rename(parent/"old-project");project.mkdir(mode=0o700)
            with self.assertRaisesRegex(ValueError,"preview again"):install("install",*args,preview["confirmation"])
            self.assertEqual(list(project.iterdir()),[])
            skills=project/".agents/skills";skills.parent.mkdir(mode=0o700);skills.mkdir(mode=0o700)
            preview=install("preview",*args)
            skills.rename(project/".agents/old-skills");skills.mkdir(mode=0o700)
            with self.assertRaisesRegex(ValueError,"preview again"):install("install",*args,preview["confirmation"])
            self.assertEqual(list(skills.iterdir()),[])

    def test_atomic_no_replace_and_owned_stage_cleanup(self):
        from unittest.mock import patch
        import engine.python.skill_install as module
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder);skills=project/".agents/skills";skills.parent.mkdir(mode=0o700);skills.mkdir(mode=0o700)
            preview=install("preview","codex",folder)
            original=module._rename_noreplace
            def race(parent,old,new):
                target=skills/new;target.mkdir()
                (target/"owner-content").write_text("not ours")
                return original(parent,old,new)
            with patch.object(module,"_rename_noreplace",side_effect=race):
                with self.assertRaises(OSError):install("install","codex",folder,preview["confirmation"])
            self.assertEqual([entry.name for entry in skills.iterdir()],["productbrain"])
            self.assertEqual((skills/"productbrain/owner-content").read_text(),"not ours")

    def test_exact_uninstall_preview_refuses_changed_receipt_and_added_data(self):
        with tempfile.TemporaryDirectory() as folder:
            args=("codex",folder)
            install("install",*args,install("preview",*args)["confirmation"])
            target=Path(folder)/".agents/skills/productbrain"
            review=install("preview_uninstall",*args)
            self.assertTrue(all("+++ /dev/null" in value for value in review["diff"].values()))
            (target/"owner-note.md").write_text("keep")
            with self.assertRaisesRegex(ValueError,"skill files changed"):
                install("uninstall",*args,review["confirmation"])
            self.assertEqual((target/"owner-note.md").read_text(),"keep")
            (target/"owner-note.md").unlink()
            fresh=install("preview_uninstall",*args)
            self.assertEqual(install("uninstall",*args,fresh["confirmation"])["state"],"uninstalled")
            self.assertFalse(target.exists())

    def test_packaged_entry_fixture_under_permissive_umask_and_real_denial(self):
        import shlex
        import subprocess
        import sys
        from scripts.smoke_linux_skill import run
        engine=Path(__file__).resolve().parents[1]/"engine/python/handshake.py"
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            wrapper=root/"engine-entry"
            wrapper.write_text("#!/bin/sh\n[ \"$1\" = skill ] || exit 2\nshift\nexec "+
                shlex.quote(sys.executable)+" "+shlex.quote(str(engine))+" --skill \"$@\"\n")
            wrapper.chmod(0o700)
            previous=os.umask(0o002)
            try:
                # Run the existing real CLI smoke function under the exact
                # permissive ambient mask using the actual source engine
                # dispatch. Native packaging remains a hosted obligation.
                run(str(wrapper),str(root))
                foreign=root/"owner-project";foreign.mkdir(mode=0o700)
                host=foreign/".agents";host.mkdir(mode=0o775)
                skills=host/"skills";skills.mkdir(mode=0o700)
                (skills/"unrelated.txt").write_text("unrelated owner data")
                result=subprocess.run([str(wrapper),"skill","preview","codex",str(foreign)],
                    capture_output=True,text=True,check=False,timeout=10)
                self.assertEqual(result.returncode,2)
                self.assertEqual(json.loads(result.stdout),{"state":"refused","reason":"choose owner-controlled skill directories"})
                self.assertEqual(stat.S_IMODE(host.stat().st_mode),0o775)
                self.assertEqual({p.name for p in skills.iterdir()},{"unrelated.txt"})
                self.assertEqual((skills/"unrelated.txt").read_text(),"unrelated owner data")
            finally:
                os.umask(previous)
