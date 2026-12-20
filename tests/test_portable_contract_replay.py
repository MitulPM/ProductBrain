import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engine.python.portable_contract_replay import replay


class PortableContractReplayTest(unittest.TestCase):
    def test_sealed_fixture_output_have_only_verified_flags(self):
        proof = replay()
        self.assertEqual(proof.pop("state"), "portable_contract_replay")
        self.assertEqual(len(proof), 15)
        self.assertTrue(all(value is True for value in proof.values()))

    @unittest.skipUnless(sys.platform == "linux", "Fixture command is Linux-only")
    def test_engine_cli_requires_fixed_env_and_stays_out_of_normal_user_paths(self):
        entry = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = os.environ | {"HOME":str(root),"XDG_DATA_HOME":str(root/"data"),"TMPDIR":str(root)}
            env.pop("PB_PORTABLE_CONTRACT_FIXTURE",None)
            command = [sys.executable,str(entry),"--portable-contract-fixture"]
            denied = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=8)
            self.assertEqual((denied.returncode,denied.stdout), (2,""))
            allowed = subprocess.run(command,cwd=root,env=env | {"PB_PORTABLE_CONTRACT_FIXTURE":"1"},
                                     capture_output=True,text=True,timeout=8)
            self.assertEqual(allowed.returncode,0,allowed.stderr)
            self.assertEqual(json.loads(allowed.stdout),replay())
            self.assertEqual(list(root.iterdir()),[])
