"""The changed-source replay is fixed and creates only disposable fixture records."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

_ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
_FLAGS = ("fixture_only","one_material_question","exact_old_and_new","format_only_and_unrelated_unchanged",
          "relocation_not_remapped","repeat_stable","revoked_fail_closed","dated_fallback",
          "decision_packet_receipt_unchanged")


@unittest.skipUnless(sys.platform == "linux","The sealed replay packages for Linux.")
class ChangedEvidenceReplayTests(unittest.TestCase):
    def test_rejects_unmarked_or_caller_supplied_input_and_cleans_up(self):
        with TemporaryDirectory() as scratch:
            env=dict(os.environ,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_CHANGED_EVIDENCE_FIXTURE",None)
            argv=[sys.executable,str(_ENTRY),"--changed-evidence-fixture"]
            run=subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((run.returncode,run.stdout),(2,b""))
            env["PB_CHANGED_EVIDENCE_FIXTURE"]="1"
            run=subprocess.run([*argv,"--input=workspace.sqlite"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((run.returncode,run.stdout),(2,b""))
            run=subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(run.stdout),{"state":"changed_evidence_replay",**dict.fromkeys(_FLAGS,True)})
            self.assertEqual(list(Path(scratch).iterdir()),[])


if __name__ == "__main__":
    unittest.main()
