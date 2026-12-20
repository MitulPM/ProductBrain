"""The sealed one-file watcher replay rejects untrusted flags and leaves nothing behind."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
GUARD = "PB_SELECTED_FILE_WATCH_FIXTURE"
RESULT = {
    "state":"selected_file_watch_replay","fixture_only":True,"coalesced":True,"unstable_denied":True,
    "exact_history":True,"missed_reconciled":True,"symlink_denied":True,
    "revoked_no_effect":True,"unrelated_unread":True,"no_daemon":True,
}


@unittest.skipUnless(sys.platform=="linux","The sealed watcher fixture is Linux-only.")
class SelectedFileReplayTest(unittest.TestCase):
    def test_exact_fixed_command_and_no_workspace_path_or_durable_files(self):
        with TemporaryDirectory() as scratch:
            private=Path(scratch)
            opts={"cwd":private,"capture_output":True,"timeout":8}
            args=[sys.executable,str(ENTRY),"--selected-file-watch-fixture"]
            env=dict(os.environ, HOME=scratch,TMPDIR=scratch,XDG_DATA_HOME=scratch,PYTHONDONTWRITEBYTECODE="1")
            env.pop(GUARD,None)
            for guard in (None,"incorrect","1"):
                if guard is not None:
                    env[GUARD]=guard
                attempt=args if guard!="1" else [*args,"--input=untrusted-folder"]
                refused=subprocess.run(attempt,env=env,**opts)
                self.assertEqual((refused.returncode,refused.stdout),(2,b""))
                self.assertEqual(list(private.iterdir()),[])
            result=subprocess.run(args,env=env,check=True,**opts)
            self.assertLess(len(result.stdout),2048)
            self.assertEqual(json.loads(result.stdout),RESULT)
            self.assertEqual(list(private.iterdir()),[])


if __name__ == "__main__":
    unittest.main()
