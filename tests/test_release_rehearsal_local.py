import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/"scripts/rehearse_release_local.py"


@unittest.skipUnless(shutil.which("git"),"local Git is required")
class IsolatedReleaseRehearsal(unittest.TestCase):
    def test_clean_fixture_exact_download_rollback_and_holds(self):
        with TemporaryDirectory(prefix="fixture-input-") as folder:
            root=Path(folder)
            sentinel=root/"keep-this-unchanged"
            sentinel.write_text("outside rehearsal",encoding="utf-8")
            first=subprocess.run([sys.executable,SCRIPT],cwd=root,capture_output=True,
                                 env={**os.environ,"GIT_DIR":str(root/"do-not-use")},check=True,timeout=30)
            self.assertEqual(list(root.iterdir()),[sentinel])
        proof=json.loads(first.stdout)
        for key in ("rehearsal_only","linear","fresh_exact_download","annotated","fixture_rollback",
                    "prior_ref_preserved","discarded"):
            self.assertTrue(proof[key],key)
        self.assertEqual(proof["withheld"],dict.fromkeys(
            ("missing-check","changed-candidate","version-reused","wrong-tag","hash-mismatch",
             "wrong-tag-object","lightweight-tag-object"),True))
        self.assertNotEqual(proof["candidate_tree"],proof["prior_fixture_tree"])
        self.assertNotEqual(proof["candidate_fixture_sha256"],proof["prior_fixture_sha256"])

    def test_no_destination_or_version_argument_is_available(self):
        denied=subprocess.run([sys.executable,SCRIPT,"--target","owner-repository"],
                              capture_output=True,timeout=5)
        self.assertEqual(denied.returncode,2)
        self.assertEqual(denied.stdout,b"")
