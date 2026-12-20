"""Loopback process identity regressions; no product operation exposed."""
from dataclasses import replace
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import unittest

if sys.platform == "linux":
    from engine.python.workspace_ipc import Identity, LocalPeerError, join

DAEMON = """
from dataclasses import asdict
import json, sys
from engine.python.workspace_ipc import LocalPeerError, open_listener, owner_identity, serve_hello
from engine.python.workspace_lock import own_workspace
with own_workspace(sys.argv[1]) as fd:
    identity = owner_identity(fd)
    with open_listener(sys.argv[2], identity) as (listener, endpoint):
        print(json.dumps([str(endpoint), asdict(identity)]), flush=True)
        try:
            serve_hello(listener, identity)
        except LocalPeerError:
            raise SystemExit(3)
"""


@unittest.skipUnless(sys.platform == "linux", "Linux local socket implementation")
class LocalIPCTest(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory(prefix="pb ipc ")
        self.addCleanup(self.sandbox.cleanup)
        root = Path(self.sandbox.name)
        self.workspace = root / "workspace"
        self.runtime = root / "runtime"
        self.workspace.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)

    def owner(self):
        child = subprocess.Popen(
            [sys.executable, "-c", DAEMON, str(self.workspace), str(self.runtime)],
            stdout=subprocess.PIPE, text=True,
        )
        def cleanup():
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            child.stdout.close()
        self.addCleanup(cleanup)
        ready, _, _ = select.select([child.stdout], [], [], 5)
        self.assertTrue(ready, "workspace owner failed to start")
        line = child.stdout.readline()
        self.assertTrue(line, "workspace owner exited before announcing its endpoint")
        endpoint, record = json.loads(line)
        return child, Path(endpoint), Identity(**record)

    def test_wrong_pid_or_wrong_workspace_cannot_attach(self):
        child, endpoint, identity = self.owner()
        with self.assertRaises((LocalPeerError, ConnectionError)):
            join(endpoint, replace(identity, workspace="other"))
        self.assertEqual(child.wait(timeout=5), 3)
        child, endpoint, identity = self.owner()
        with self.assertRaisesRegex(LocalPeerError, "wrong process identity"):
            join(endpoint, replace(identity, pid=os.getpid()))

    def test_matches_workspace_and_server_peer_and_removes_only_own_socket(self):
        child, endpoint, identity = self.owner()
        self.assertEqual(endpoint.stat().st_mode & 0o777, 0o600)
        other = self.runtime / "other-item"
        other.write_text("preserve")
        self.assertEqual(join(endpoint, identity), identity)
        self.assertEqual(child.wait(timeout=5), 0)
        self.assertFalse(endpoint.exists())
        self.assertEqual(other.read_text(), "preserve")

    def test_wrong_protocol_is_rejected_without_status_or_metadata(self):
        child, endpoint, identity = self.owner()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(str(endpoint))
            body = {"operation": "hello", "version": 99, "workspace": identity.workspace,
                    "incarnation": identity.incarnation, "nonce": "a" * 32}
            sock.sendall(json.dumps(body).encode() + b"\n")
            self.assertEqual(sock.recv(1024), b"")
        self.assertEqual(child.wait(timeout=5), 3)
