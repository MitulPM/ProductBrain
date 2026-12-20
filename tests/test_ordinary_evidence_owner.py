"""Ordinary desktop-owner acceptance over private Unix IPC; not a packaged GUI test."""
import base64
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action as draft_action
from engine.python.evidence_api import action as evidence_action

if sys.platform == "linux":
    from engine.python.workspace_ipc import MAX_DESKTOP_FRAME, VERSION, _read_frame, _require_peer, _send_frame


@unittest.skipUnless(sys.platform == "linux", "Linux workspace-owner IPC")
class OrdinaryEvidenceOwner(unittest.TestCase):
    @contextmanager
    def owner(self, workspace, runtime):
        env = {key: value for key, value in os.environ.items() if not key.startswith("PRODUCTBRAIN_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with subprocess.Popen(
            [sys.executable, "-m", "engine.python.handshake", "--workspace-owner"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd=Path(__file__).resolve().parents[1],
        ) as child:
            try:
                boot = {"workspace": str(workspace), "runtime": str(runtime)}
                child.stdin.write(json.dumps(boot).encode() + b"\n")
                child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], 5)[0], "owner did not report startup")
                line = child.stdout.readline()
                self.assertTrue(line, "owner exited without startup acknowledgment")
                ready = json.loads(line)
                self.assertEqual(ready["state"], "owned")
                self.assertEqual(ready["pid"], child.pid)
                # Only this test's private, disposable owner record; matches native entry.
                rendezvous = workspace / ".productbrain.owner.json"
                self.assertEqual(rendezvous.stat().st_mode & 0o777, 0o600)
                key = json.loads(rendezvous.read_text(encoding="utf-8"))["desktop_key"]
                base = {"version": VERSION, "workspace": ready["workspace"], "incarnation": ready["incarnation"]}

                def invoke(operation, value):
                    nonce = secrets.token_hex(16)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
                        stream.settimeout(4)
                        stream.connect(ready["endpoint"])
                        _require_peer(stream, child.pid)
                        _send_frame(stream, dict(base, operation=operation, value=value, key=key, nonce=nonce),
                                    MAX_DESKTOP_FRAME)
                        reply = _read_frame(stream, MAX_DESKTOP_FRAME)
                    self.assertEqual({k: v for k, v in reply.items() if k != "value"},
                                     dict(base, operation=operation + "_result", nonce=nonce))
                    return reply["value"]

                yield invoke
                child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)
                self.assertFalse(rendezvous.exists())
                self.assertFalse(Path(ready["endpoint"]).exists())
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)

    @staticmethod
    @contextmanager
    def direct_actions(workspace, _runtime):
        def invoke(operation, payload):
            action = evidence_action if operation in {"add_evidence", "read_evidence"} else draft_action
            return action(workspace, operation, payload)
        yield invoke

    def test_ordinary_storage_actions_reopen_original_and_preserve_draft(self):
        self.exercise(self.direct_actions)

    def test_ordinary_owner_ipc_reopens_original_after_owner_restart(self):
        # An explicitly socket-disabled executor can still run the real storage
        # acceptance above. Do not replace failed owner startup with a mock.
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EACCES}:
                self.skipTest("local environment denies AF_UNIX sockets; ordinary owner IPC not exercised")
            raise
        self.exercise(self.owner, owner_boundary=True)

    def exercise(self, launch, *, owner_boundary=False):
        with TemporaryDirectory(prefix="pb-owner-") as directory:
            root = Path(directory)
            workspace, runtime = root / "workspace", root / "runtime"
            workspace.mkdir(mode=0o700)
            runtime.mkdir(mode=0o700)
            with launch(workspace, runtime) as invoke:
                if owner_boundary:
                    self.assertEqual(invoke("provenance_fixture", None), {"state": "unavailable"})
                initial = invoke("read_draft", None)["record"]
                self.assertEqual(initial["revision"], 0)
                initial["body"]["title"] = "Guest invitation conditions"
                initial["body"]["cases"][0].update(
                    name="Earlier invitations", condition="The guest was invited before the policy changed.",
                    outcome=None,
                )
                self.assertEqual(invoke("save_draft", {"revision": 0, "body": initial["body"]})["state"], "saved")
                saved = invoke("read_draft", None)["record"]

                def attach(content, replaces=None):
                    reply = invoke("add_evidence", {"caption": "Invitations.md",
                                   "bytes": base64.b64encode(content).decode("ascii"), "replaces": replaces})
                    self.assertEqual(reply["state"], "added")
                    return reply["reference"]

                prior_line = "Earlier invitations must be reviewed before changing access. ₹\r\n".encode()
                original = attach(b"Original rules\r\n" + prior_line)
                correction_line = b"New invitations only.\n"
                replaced = attach(b"Corrected rules\n" + correction_line, original)
                self.assertNotEqual(original, replaced)
                self.assertEqual(invoke("read_draft", None)["record"], saved)

            with launch(workspace, runtime) as invoke:
                def read(reference, start=2, end=2):
                    return invoke("read_evidence", {"reference": reference, "start_line": start,
                                  "end_line": end, "include_prior": True})

                earlier = read(original)
                self.assertEqual(earlier["state"], "passage")
                self.assertEqual(earlier["passage"]["reference"], original)
                self.assertEqual(base64.b64decode(earlier["passage"]["bytes"]), prior_line)
                current = read(replaced)
                self.assertEqual(current["state"], "passage")
                self.assertEqual(current["passage"]["reference"], replaced)
                self.assertEqual(current["passage"]["prior"], original)
                self.assertEqual(base64.b64decode(current["passage"]["bytes"]), correction_line)
                self.assertEqual(read(original, 3, 3), {"state": "invalid_locator"})
                self.assertEqual(read(original, 2, 1), {"state": "invalid_locator"})
                self.assertEqual(read(secrets.token_hex(16) + "#text"), {"state": "missing"})
                self.assertEqual(read("latest"), {"state": "invalid_locator"})
                scope = {key:saved[key] for key in ("product", "draft", "revision", "receipt")}
                scope["case_id"] = saved["body"]["active_case"]
                self.assertEqual(invoke("read_draft", scope), {
                    "state":"saved_case",
                    "record": {**{key:saved[key] for key in ("product", "draft", "revision", "receipt")},
                               "title":saved["body"]["title"], "case":saved["body"]["cases"][0]},
                })
                self.assertEqual(invoke("read_draft", {**scope, "revision":0}), {"state": "invalid"})
                self.assertEqual(invoke("read_draft", {**scope, "revision":scope["revision"] + 1}), {"state": "stale"})
                self.assertEqual(invoke("read_draft", {**scope, "case_id":"0" * 32}), {"state": "stale"})
                reload_scope = {"product": saved["product"], "draft": saved["draft"], "mode": "latest_saved"}
                self.assertEqual(invoke("read_draft", reload_scope), {"state": "draft", "record": saved})
                self.assertEqual(invoke("read_draft", {**reload_scope, "draft":"0" * 32}), {"state": "unavailable"})
                self.assertEqual(invoke("read_draft", None)["record"], saved)
