"""Exercise the exact fixture entrypoint used after packaged verification."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
MARKER = "PB_STAKEHOLDER_DOCUMENT_FIXTURE"
RESULT = {
    "state":"stakeholder_document_replay", "fixture_only":True, "deterministic":True,
    "accessible_headings":True, "eight_citations":True, "rtl_preserved":True, "figure_alt_caption":True,
    "no_remote_or_active":True, "protected_exact":True, "reviewed_public_redaction":True,
    "audience_binding_removed":True, "manifest_required":True, "markdown_fallback":True,
}


@unittest.skipUnless(sys.platform == "linux", "The sealed packaged fixture is Linux-only.")
class DocumentReplayTest(unittest.TestCase):
    def test_fixed_command_reports_only_boolean_checks_and_never_creates_a_file(self):
        with TemporaryDirectory() as stage:
            env = dict(os.environ, HOME=stage, TMPDIR=stage, XDG_DATA_HOME=stage, PYTHONDONTWRITEBYTECODE="1")
            env.pop(MARKER,None)
            argv = [sys.executable,str(HANDSHAKE),"--stakeholder-document-fixture"]
            for scenario in (None, "wrong"):
                if scenario is not None:
                    env[MARKER]=scenario
                refused = subprocess.run(argv,cwd=stage,env=env,capture_output=True,timeout=8)
                self.assertEqual((refused.returncode,refused.stdout),(2,b""))
                self.assertEqual(list(Path(stage).iterdir()),[])
            env[MARKER]="1"
            refused = subprocess.run([*argv,"--input=untrusted.html"],cwd=stage,env=env,capture_output=True,timeout=8)
            self.assertEqual((refused.returncode,refused.stdout),(2,b""))
            checked = subprocess.run(argv,cwd=stage,env=env,capture_output=True,timeout=8,check=True)
            self.assertLess(len(checked.stdout),2048)
            self.assertEqual(json.loads(checked.stdout),RESULT)
            self.assertEqual(list(Path(stage).iterdir()),[])


if __name__ == "__main__":
    unittest.main()
