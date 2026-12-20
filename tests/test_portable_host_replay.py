import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engine.python.portable_host_replay import replay


class PortableHostReplay(unittest.TestCase):
    def test_combined_fixed_flags_no_source_text_or_authority(self):
        observed = replay()
        self.assertEqual(observed.pop("state"),"portable_host_replay")
        self.assertEqual(len(observed),18)
        self.assertTrue(all(value is True for value in observed.values()))

    @unittest.skipUnless(sys.platform=="linux","Sealed replay is Linux-only")
    def test_fixed_environment_guard_and_no_ordinary_workspace_io(self):
        entry = Path(__file__).resolve().parents[1]/"engine/python/handshake.py"
        command = [sys.executable,str(entry),"--portable-host-fixture"]
        with tempfile.TemporaryDirectory() as root:
            env = os.environ | {"HOME":root,"TMPDIR":root,"XDG_DATA_HOME":str(Path(root)/"data")}
            env.pop("PB_PORTABLE_HOST_FIXTURE",None)

            def run(args,bits):
                return subprocess.run(args,cwd=root,env=bits,capture_output=True,text=True,timeout=12)

            denied = run(command,env)
            self.assertEqual((denied.returncode,denied.stdout),(2,""))
            env["PB_PORTABLE_HOST_FIXTURE"] = "1"
            extra = run(command+["--input=ordinary-workspace"],env)
            self.assertEqual((extra.returncode,extra.stdout),(2,""))
            passed = run(command,env)
            self.assertEqual(passed.returncode,0,passed.stderr)
            self.assertEqual(json.loads(passed.stdout),replay())
            self.assertEqual(list(Path(root).iterdir()),[])
