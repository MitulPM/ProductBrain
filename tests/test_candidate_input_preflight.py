import importlib.util
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

spec=importlib.util.spec_from_file_location("inventory",
    Path(__file__).resolve().parents[1]/"scripts/preflight_candidate_inputs.py")
audit=importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


@unittest.skipUnless(shutil.which("git"),"Git is needed for the local object fixture")
class CandidateInputPreflight(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix="pb candidate test ")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.git("init","-q")
        for path in audit.INPUTS:
            item=self.root/path
            item.parent.mkdir(parents=True,exist_ok=True)
            item.write_text("fixture file\n")
        (self.root/"desktop/package.json").write_text('{"version":"0.0.3","private":true}')
        (self.root/"desktop/package-lock.json").write_text(
            '{"version":"0.0.3","packages":{"":{"version":"0.0.3"}}}')
        (self.root/"desktop/src-tauri/tauri.conf.json").write_text(
            '{"version":"0.0.3","bundle":{"targets":["deb"]}}')
        (self.root/"desktop/src-tauri/Cargo.toml").write_text('[package]\nversion="0.0.3"\npublish=false\n')
        (self.root/".github/workflows/desktop-linux.yml").write_text(
            'python-version: "3.12"\nnode-version: "24"\nrustup toolchain install 1.94.0\n')
        self.commit()
        self.original=(self.git("rev-parse","HEAD"),self.git("rev-parse","HEAD^{tree}"))

    def git(self,*args):
        return subprocess.check_output(["git","-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                                        "-c","commit.gpgSign=false",*args],
                                       cwd=self.root,text=True,timeout=6).strip()

    def commit(self):
        self.git("add",".")
        self.git("commit","-qm","synthetic input")

    def current(self):
        return audit.inventory(self.root,self.git("rev-parse","HEAD"),self.git("rev-parse","HEAD^{tree}"))

    def test_ignores_untracked_and_modified_working_bytes(self):
        baseline=self.current()
        (self.root/".env.local").write_text("test-only placeholder")
        (self.root/"desktop/package.json").write_text("Broken working tree")
        self.assertEqual(self.current(),baseline)
        self.assertFalse(baseline["artifacts_built"])
        self.assertFalse(baseline["sbom_generated"])
        self.assertEqual(baseline["python_wheel_sdist"],"blocked-no-root-distribution-manifest")

    def test_tree_mismatch_and_recomputed_inventory(self):
        (self.root/"desktop/src-tauri/Cargo.lock").write_text("fixture change")
        self.commit()
        with self.assertRaisesRegex(audit.InventoryWithheld,"tree changed"):
            audit.inventory(self.root,self.git("rev-parse","HEAD"),self.original[1])
        revised=self.current()
        original=audit.inventory(self.root,*self.original)
        self.assertNotEqual(revised["tracked_inventory_sha256"],original["tracked_inventory_sha256"])
        self.assertNotEqual(revised["packaging_inputs_sha256"]["desktop/src-tauri/Cargo.lock"],
                            original["packaging_inputs_sha256"]["desktop/src-tauri/Cargo.lock"])

    def test_private_name_is_denied_without_disclosure(self):
        (self.root/"private").mkdir()
        (self.root/"private/unshared-account-snapshot.txt").write_text("sensitive fixture bytes")
        self.commit()
        with self.assertRaisesRegex(audit.InventoryWithheld,"private-or-generated-path") as raised:
            self.current()
        self.assertNotIn("unshared-account",str(raised.exception))
        self.assertNotIn("sensitive fixture",str(raised.exception))

    def test_unreviewed_media_and_links_denied(self):
        (self.root/"portrait.webp").write_text("fixture image bytes")
        (self.root/"local-link").symlink_to("/outside")
        self.commit()
        with self.assertRaisesRegex(audit.InventoryWithheld,r"unreviewed-media-path \(1\)") as error:
            self.current()
        self.assertIn("unsafe-path-or-object",str(error.exception))

    def test_candidate_version_disagreement_withheld(self):
        manifest=self.root/"desktop/package.json"
        manifest.write_text('{"version":"0.1.0","private":true}')
        self.commit()
        with self.assertRaisesRegex(audit.InventoryWithheld,"versions disagree"):
            self.current()
