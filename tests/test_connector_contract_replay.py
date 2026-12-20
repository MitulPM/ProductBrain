"""The packaged fixture accepts one flag and emits no provider metadata."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
FLAGS = ("fixture_only", "misbound_identity", "mismatched_grant", "queued_cancelled",
         "cancelled_not_checkpointed", "revoked_inflight", "retained_typed", "unrelated_available",
         "redacted", "explicit_tombstone")


@unittest.skipUnless(sys.platform == "linux", "The sealed replay packages for Linux.")
class ConnectorReplay(unittest.TestCase):
    def test_fixed_inputs_no_raw_metadata_or_workspace(self):
        with TemporaryDirectory() as scratch:
            env = dict(os.environ, TMPDIR=scratch, XDG_DATA_HOME=scratch, PYTHONDONTWRITEBYTECODE="1")
            env.pop("PB_CONNECTOR_CONTRACT_FIXTURE", None)
            argv = [sys.executable, str(HANDSHAKE), "--connector-contract-fixture"]
            ignored = subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((ignored.returncode, ignored.stdout), (2, b""))
            env["PB_CONNECTOR_CONTRACT_FIXTURE"] = "1"
            ignored = subprocess.run([*argv, "--provider=untrusted"],cwd=scratch,env=env,timeout=8,capture_output=True)
            self.assertEqual((ignored.returncode, ignored.stdout), (2, b""))
            accepted = subprocess.run(argv,cwd=scratch,env=env,timeout=8,capture_output=True,check=True)
            self.assertEqual(json.loads(accepted.stdout), {"state":"connector_contract_replay", **dict.fromkeys(FLAGS,True)})
            self.assertEqual(accepted.stderr, b"")
            self.assertEqual(list(Path(scratch).iterdir()), [])
