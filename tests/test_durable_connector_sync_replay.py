"""Exercise the same sealed CLI as the packaged desktop qualification."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
GATE = "PB_DURABLE_CONNECTOR_SYNC_FIXTURE"
KEYS = ("fixture_only","atomic_restart","last_good_retained","expired_fence_refused",
        "one_revision","reply_loss_replay","account_isolated")


@unittest.skipUnless(sys.platform=="linux","Synthetic process cuts are Linux-only.")
class PackagedConnectorSyncTest(unittest.TestCase):
    def test_fixed_seal_restart_and_cleanup(self):
        with TemporaryDirectory() as temp:
            stage=Path(temp)
            env=dict(os.environ,HOME=temp,TMPDIR=temp,XDG_DATA_HOME=temp,PYTHONDONTWRITEBYTECODE="1")
            env.pop(GATE,None)
            args=[sys.executable,str(ENTRY),"--durable-connector-sync-fixture"]
            for value in (None,"incorrect","1"):
                if value is not None:
                    env[GATE]=value
                bad=args if value!="1" else [*args,"--input=ordinary-workspace"]
                refused=subprocess.run(bad,env=env,cwd=stage,capture_output=True,timeout=8)
                self.assertEqual((refused.returncode,refused.stdout),(2,b""))
                self.assertEqual(list(stage.iterdir()),[])
            actual=subprocess.run(args,env=env,cwd=stage,capture_output=True,timeout=8,check=True)
            self.assertLess(len(actual.stdout),2048)
            self.assertEqual(json.loads(actual.stdout),{"state":"durable_connector_sync_replay",**dict.fromkeys(KEYS,True)})
            self.assertEqual(list(stage.iterdir()),[])


if __name__ == "__main__":
    unittest.main()
