"""The sealed offline replay can neither open a socket nor populate an ordinary data dir."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HANDSHAKE = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
FLAGS = ("fixture_only", "private_quiet", "approved_hosts_fields_only", "read_only",
         "quarantined_after_revoke", "scoped_dated_retention", "unrelated_available",
         "global_off", "deletion_separate", "manifest_live_unverified")


@unittest.skipUnless(sys.platform == "linux", "The sealed replay packages for Linux.")
class ContainmentReplay(unittest.TestCase):
    def test_guard_exact_boolean_marker_no_sockets_or_workspace(self):
        with TemporaryDirectory() as scratch:
            env = {"TMPDIR":scratch, "XDG_DATA_HOME":scratch, "HOME":scratch, "PYTHONDONTWRITEBYTECODE":"1"}
            argv = [sys.executable, str(HANDSHAKE), "--connector-containment-fixture"]
            missing = subprocess.run(argv,cwd=scratch,env=env,capture_output=True,timeout=8)
            self.assertEqual((missing.returncode,missing.stdout),(2,b""))
            env["PB_CONNECTOR_CONTAINMENT_FIXTURE"] = "1"
            extra = subprocess.run([*argv,"--destination=foreign.invalid"],cwd=scratch,env=env,capture_output=True,timeout=8)
            self.assertEqual((extra.returncode,extra.stdout),(2,b""))
            audit = """
import runpy, sys
def deny_io(event, args):
    if event.startswith("socket.") or event in ("urllib.Request", "subprocess.Popen"):
        raise RuntimeError("Unexpected network or process operation")
sys.addaudithook(deny_io)
path = sys.argv[1]
sys.path.insert(0, path.rsplit("/",1)[0])
sys.argv = [path, "--connector-containment-fixture"]
runpy.run_path(path, run_name="__main__")
"""
            verified = subprocess.run([sys.executable,"-B","-c",audit,str(HANDSHAKE)],
                                      cwd=scratch,env=env,capture_output=True,timeout=8,check=True)
            self.assertEqual(json.loads(verified.stdout),{"state":"connector_containment_replay",**dict.fromkeys(FLAGS,True)})
            self.assertNotIn(b"://",verified.stdout)
            self.assertNotIn(b".invalid",verified.stdout)
            self.assertNotIn(b"packet_capture",verified.stdout)
            self.assertEqual(verified.stderr,b"")
            self.assertEqual(list(Path(scratch).iterdir()),[])
