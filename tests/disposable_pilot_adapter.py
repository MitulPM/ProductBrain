"""Fixed offline adapter for one known lab application. Not a product API."""
from contextlib import closing
from dataclasses import dataclass
from tempfile import TemporaryDirectory
from hashlib import sha256
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import time_ns
from uuid import uuid4
from zipapp import create_archive

from engine.python.approved_build_target import ObservedBuild
from engine.python.implementation_evidence import Artifact, ObservationRecord

ACCOUNT = "invited-guest"
COMMENT = "Independent persistence probe"


@dataclass(frozen=True)
class FrozenPilot:
    archive: bytes
    snapshot: bytes
    snapshot_digest: str
    observed_at: int


def freeze_database(database, private):
    frozen=private/"snapshot.sqlite3"
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as source, \
            closing(sqlite3.connect(frozen)) as dest:
        source.execute("PRAGMA query_only=ON")
        source.backup(dest)
        if dest.execute("PRAGMA journal_mode=DELETE").fetchone()!=("delete",):
            raise AssertionError("Could not freeze committed SQLite state.")
    frozen.chmod(0o400)
    if any(Path(str(frozen)+sidecar).exists() for sidecar in ("-wal","-shm","-journal")):
        raise AssertionError("Snapshot is not standalone.")
    return frozen.read_bytes()


def run_known_pilot(root, delta):
    # The runner owns an isolated directory and never receives an archive or
    # SQLite path to execute or reopen from the caller.
    with TemporaryDirectory(prefix="pilot-private-",dir=root) as folder:
        return _run_known_pilot(Path(folder), delta)


def _run_known_pilot(root, delta):
    if delta not in (0, 1):
        raise ValueError("Select a fixed synthetic variant.")
    source = root / f"pilot-source-{delta}"
    source.mkdir(mode=0o700)
    (source / "__main__.py").write_bytes((Path(__file__).parent / "disposable_pilot" / "app.py").read_bytes())
    condition = "role in ('editor', 'guest')" if delta == 1 else "role == 'editor'"
    (source / "policy.py").write_text(f"def grants_billable_access(role):\n    return {condition}\n", encoding="utf-8")
    binary = root / f"pilot-{delta}.pyz"
    create_archive(source, binary)
    archive=binary.read_bytes()
    binary.chmod(0o400)
    run = ObservedBuild(sha256(archive).hexdigest(), "pilot-"+sys.platform, uuid4().hex, time_ns()//1_000_000)
    database = root / f"pilot-{delta}.sqlite3"
    for action, argument in (("initialize", "-"), ("invite", ACCOUNT), ("comment", ACCOUNT+":"+COMMENT)):
        if sha256(binary.read_bytes()).hexdigest()!=run.artifact_digest:
            raise AssertionError("Artifact changed.")
        subprocess.run([sys.executable,"-I",str(binary),str(database),action,argument],
                       cwd=root,check=True,timeout=5)
    if sha256(binary.read_bytes()).hexdigest()!=run.artifact_digest:
        raise AssertionError("Artifact changed.")
    snapshot=freeze_database(database,root)
    return run,FrozenPilot(archive,snapshot,sha256(snapshot).hexdigest(),time_ns()//1_000_000)


def observe_known_pilot(bundle, target, selected, authorized_run):
    if selected!=authorized_run or selected.artifact_digest!=target.build:
        return ()
    if type(bundle) is not FrozenPilot:
        return ()
    state_digest,observed_at=bundle.snapshot_digest,bundle.observed_at
    if sha256(bundle.archive).hexdigest()!=selected.artifact_digest or sha256(bundle.snapshot).hexdigest()!=state_digest:
        return ()
    try:
        with closing(sqlite3.connect(":memory:")) as reader:
            reader.deserialize(bundle.snapshot)
            reader.execute("PRAGMA query_only=ON")
            reader.execute("PRAGMA trusted_schema=OFF")
            reader.execute("BEGIN")
            comment=reader.execute("SELECT body FROM thread_comments WHERE account=?", (ACCOUNT,)).fetchall()
            seats=reader.execute("SELECT COUNT(*) FROM entitlements").fetchone()[0]
    except sqlite3.Error:
        return ()
    def proof(name, value, unit, method, modality):
        return ObservationRecord(target,name,value,unit,observed_at,observed_at,method,
            Artifact(f"{state_digest}:{name}#artifact",state_digest,None,None),"machine_checked",
            "disposable-pilot-observer",modality,f"{target.build}:{name}","offline-disposable-pilot")
    return (proof("comment",comment==[(COMMENT,)],"boolean","comment-readback","interaction-record"),
            proof("billing",seats,"seats","billing-readback","seat-record"))
