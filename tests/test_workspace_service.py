"""Process lifecycle for the packaged engine's workspace entry point."""
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"


@unittest.skipUnless(sys.platform == "linux", "Linux workspace service")
class WorkspaceServiceTest(unittest.TestCase):
    def test_rejects_non_absolute_and_unselected_workspace(self):
        for request in (
            {},
            {"workspace": "relative", "runtime": "/tmp"},
            {"workspace": "/synthetic\u0000target", "runtime": "/tmp"},
        ):
            result = subprocess.run(
                [sys.executable, str(ENTRY), "--workspace-owner"],
                input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout), {"state": "unavailable"})

    def test_parent_pipe_release_and_one_owner(self):
        with tempfile.TemporaryDirectory(prefix="pb service ") as temp:
            root = Path(temp)
            workspace = root / "private café"
            runtime = root / "run"
            workspace.mkdir(mode=0o700)
            runtime.mkdir(mode=0o700)
            request = json.dumps({"workspace": str(workspace), "runtime": str(runtime)}) + "\n"
            command = [sys.executable, str(ENTRY), "--workspace-owner"]
            owner = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                owner.stdin.write(request)
                owner.stdin.flush()
                ready, _, _ = select.select([owner.stdout], [], [], 5)
                self.assertTrue(ready, "owner did not answer")
                result = json.loads(owner.stdout.readline())
                self.assertEqual(result["state"], "owned")
                endpoint = Path(result["endpoint"])
                self.assertTrue(endpoint.is_socket())
                contender = subprocess.run(command, input=request, capture_output=True, text=True, timeout=5)
                self.assertEqual(contender.returncode, 0, contender.stderr)
                joined = json.loads(contender.stdout)
                self.assertEqual(joined, {"state": "joined", "workspace": result["workspace"],
                                          "incarnation": result["incarnation"], "pid": result["pid"]})
                owner.stdin.close()
                self.assertEqual(owner.wait(timeout=5), 0)
                self.assertFalse(endpoint.exists())
                self.assertFalse((workspace / ".productbrain.owner.json").exists())
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=5)
                owner.stdin.close()
                owner.stdout.close()
