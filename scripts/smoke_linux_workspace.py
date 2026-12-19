"""Exercise the installed desktop, under the CI runner's isolated display and network."""
from contextlib import contextmanager
import json
from pathlib import Path
import os
import select
import sqlite3
import subprocess
import sys
from time import monotonic, sleep

MARKER = b"PRODUCTBRAIN_WORKSPACE "
DEADLINE = 30


@contextmanager
def app(binary, hold=False):
    flags = ["--workspace-lifecycle-smoke"]
    if hold:
        flags.append("--hold-workspace-smoke")
    process = subprocess.Popen([binary, *flags], stdout=subprocess.PIPE, bufsize=0)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()


def report(process, marker=MARKER):
    deadline = monotonic() + DEADLINE
    pending = bytearray()
    while deadline > monotonic() and len(pending) < 65536:
        if not select.select([process.stdout], [], [], max(0, deadline - monotonic()))[0]:
            break
        chunk = os.read(process.stdout.fileno(), 4096)
        if not chunk:
            break
        pending += chunk
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            if line.startswith(marker):
                return json.loads(line[len(marker):])
    raise AssertionError(f"The installed app did not emit a workspace result; exit={process.poll()}")


def main(binary):
    workspace = Path(os.environ["XDG_DATA_HOME"]) / "org.productbrain.desktop/workspace-v1"
    workspace.mkdir(mode=0o700, parents=True)
    fixture = workspace / "test-only.sqlite3"
    with sqlite3.connect(fixture) as db:
        db.execute("CREATE TABLE sentinel(decision TEXT NOT NULL)")
        db.execute("INSERT INTO sentinel VALUES ('commit before crash')")
    identity = workspace / ".productbrain.owner.json"
    with app(binary, hold=True) as owner:
        original = report(owner)
        assert original["phase"] == "owned", original
        old_incarnation = original["incarnation"]
        with app(binary) as client:
            attached = report(client)
            assert attached["phase"] == "joined", attached
            assert attached["incarnation"] == old_incarnation
            assert client.wait(timeout=10) == 0
        owner.kill()
        owner.wait(timeout=5)

    deadline = monotonic() + 10
    while identity.exists() and monotonic() < deadline:
        sleep(0.05)
    assert not identity.exists(), "Killing the supervising app did not release workspace authority."
    with app(binary) as successor:
        current = report(successor)
        assert current["phase"] == "owned", current
        assert current["incarnation"] != old_incarnation
        assert successor.wait(timeout=10) == 0
    with sqlite3.connect(fixture) as db:
        assert db.execute("SELECT decision FROM sentinel").fetchall() == [("commit before crash",)]
    assert not identity.exists(), "The restarted owner did not release its identity on quit."
    print("Installed workspace smoke: one owner, matching client, crash release, new incarnation, intact committed fixture.")


if __name__ == "__main__":
    main(sys.argv[1])
