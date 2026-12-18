"""Exercise the actual scoped Linux ownership primitive using disposable paths."""
from pathlib import Path
import os
import select
import sqlite3
import subprocess
import sys
import tempfile
import unittest

if sys.platform == "linux":
    from engine.python.workspace_lock import UnsafeWorkspace, WorkspaceBusy, own_workspace

WAIT = """
import sys, sqlite3
from pathlib import Path
from engine.python.workspace_lock import own_workspace
with own_workspace(sys.argv[1]):
    fixture = sqlite3.connect(Path(sys.argv[1]) / "fixture.sqlite3")
    fixture.execute("PRAGMA journal_mode=WAL")
    fixture.execute("CREATE TABLE sentinel (decision TEXT NOT NULL)")
    fixture.execute("INSERT INTO sentinel VALUES (?)", ("committed before stop",))
    fixture.commit()
    print('ready', flush=True)
    sys.stdin.read(1)
"""


@unittest.skipUnless(sys.platform == "linux", "Linux workspace implementation")
class WorkspaceLockTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="productbrain lock ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "PM café"
        self.workspace.mkdir(mode=0o700)

    def test_killed_owner_releases_lock_and_alias_has_same_owner(self):
        alias = self.root / "alias"
        alias.symlink_to(self.workspace, target_is_directory=True)
        with subprocess.Popen(
            [sys.executable, "-c", WAIT, str(alias)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as child:
            try:
                readable, _, _ = select.select([child.stdout], [], [], 5)
                self.assertTrue(readable, "owner did not establish its lock")
                self.assertEqual(child.stdout.readline().strip(), "ready")
                with self.assertRaises(WorkspaceBusy):
                    with own_workspace(self.workspace):
                        self.fail("a concurrent owner acquired the same workspace")
            finally:
                child.kill()
                child.wait(timeout=5)
        with own_workspace(self.workspace):
            self.assertTrue((self.workspace / ".productbrain.writer").is_file())
            db = sqlite3.connect(self.workspace / "fixture.sqlite3")
            try:
                self.assertEqual(db.execute("SELECT decision FROM sentinel").fetchall(),
                                 [("committed before stop",)])
            finally:
                db.close()

    def test_competing_processes_are_released_at_the_same_time(self):
        script = """
import sys
from engine.python.workspace_lock import WorkspaceBusy, own_workspace
if sys.stdin.buffer.read(1) != b"G":
    raise SystemExit(2)
try:
    with own_workspace(sys.argv[1]):
        print("owner", flush=True)
        sys.stdin.buffer.read(1)
except WorkspaceBusy:
    print("busy", flush=True)
"""
        children = []
        try:
            for _ in range(2):
                children.append(subprocess.Popen(
                    [sys.executable, "-c", script, str(self.workspace)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                ))
            for child in children:
                child.stdin.write(b"G")
                child.stdin.flush()
            observed = []
            for child in children:
                readable, _, _ = select.select([child.stdout], [], [], 5)
                self.assertTrue(readable, "contender did not respond")
                observed.append(child.stdout.readline().strip())
            self.assertCountEqual(observed, [b"owner", b"busy"])
        finally:
            for child in children:
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
                child.stdout.close()

    def test_refuses_symbolic_link_and_does_not_write_target(self):
        target = self.root / "unrelated"
        target.write_bytes(b"unchanged")
        (self.workspace / ".productbrain.writer").symlink_to(target)
        with self.assertRaises(UnsafeWorkspace):
            with own_workspace(self.workspace):
                self.fail("unsafe lock opened")
        self.assertEqual(target.read_bytes(), b"unchanged")

    def test_refuses_narrow_profile_if_owner_permissions_are_not_private(self):
        os.chmod(self.workspace, 0o755)
        with self.assertRaises(UnsafeWorkspace):
            with own_workspace(self.workspace):
                self.fail("unsafe workspace opened")
        self.assertFalse((self.workspace / ".productbrain.writer").exists())

    def test_different_workspaces_have_independent_authority(self):
        second = self.root / "Second"
        second.mkdir(mode=0o700)
        with own_workspace(self.workspace), own_workspace(second):
            self.assertTrue((second / ".productbrain.writer").exists())
