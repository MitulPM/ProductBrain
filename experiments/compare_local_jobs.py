"""Opt-in synthetic DBOS/explicit comparison. Run in a disposable DBOS venv."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.python.local_jobs import LocalJobs, _body

IDENT = "fixture-guest-comment"
INPUT = {"case": "Guest comments", "evidence": "fixture#text"}
RESULT = {"result": "Existing editors retain access"}
PHASES = ("before-claim", "after-claim", "before-commit", "after-commit")
EXIT = 62


def explicit(root, phase):
    with closing(sqlite3.connect(root / "jobs.sqlite3", isolation_level=None)) as cx:
        jobs = LocalJobs(cx, now=lambda: 150 if phase == "resume" else 100)
        jobs.enqueue(IDENT, INPUT)
        if phase == "before-claim":
            os._exit(EXIT)
        lease = jobs.claim(IDENT, 20)
        if phase == "after-claim":
            os._exit(EXIT)
        if lease:
            jobs.complete(lease, RESULT, before_commit=(lambda: os._exit(EXIT)) if phase == "before-commit" else None)
        if phase == "after-commit":
            os._exit(EXIT)
        return jobs.recover(IDENT)


def dbos_sqlite(root, phase):
    from dbos import DBOS, SetWorkflowID

    if phase == "before-claim":
        os._exit(EXIT)

    @DBOS.step()
    def effect(value):
        if phase == "after-claim":
            os._exit(EXIT)
        digest = sha256(_body(value).encode()).hexdigest()
        result = _body(RESULT)
        receipt = sha256((IDENT + ":" + digest + ":" + result).encode()).hexdigest()
        with closing(sqlite3.connect(root / "effects.sqlite3")) as cx:
            cx.execute("CREATE TABLE IF NOT EXISTS effects (job TEXT PRIMARY KEY,input_digest TEXT,result TEXT,receipt TEXT)")
            cx.execute("CREATE TABLE IF NOT EXISTS attempts (job TEXT)")
            # Required in addition to DBOS: the crash may happen after the
            # local effect commits but before the workflow step is checkpointed.
            with cx:
                cx.execute("INSERT INTO attempts VALUES (?)", (IDENT,))
                cx.execute("INSERT INTO effects VALUES (?,?,?,?) ON CONFLICT(job) DO NOTHING",
                           (IDENT, digest, result, receipt))
                if phase == "before-commit":
                    os._exit(EXIT)
            saved = cx.execute("SELECT input_digest,result,receipt FROM effects WHERE job=?", (IDENT,)).fetchone()
            if saved != (digest, result, receipt):
                raise RuntimeError("Conflicting fixture result.")
        if phase == "after-commit":
            os._exit(EXIT)
        return {"job": IDENT, "input_digest": digest, "result": RESULT, "receipt": receipt}

    @DBOS.workflow()
    def investigation(value):
        return effect(value)

    DBOS(config={"name":"productbrain-fixture", "application_version":"fixture-v1",
                 "system_database_url":f"sqlite:///{root / 'workflow.sqlite3'}",
                 "enable_otlp":False, "console_log_level":"CRITICAL"})
    DBOS.launch()
    try:
        with SetWorkflowID(IDENT):
            return investigation(INPUT)
    finally:
        DBOS.destroy()


def run(mode, root, phase):
    # Never inherit configured cloud credentials or tracing destinations.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DBOS", "OTEL", "CONDUCTOR"))}
    child = subprocess.run([sys.executable, __file__, mode, str(root), phase],
                           env=env, text=True, capture_output=True, timeout=25)
    expected = 0 if phase == "resume" else EXIT
    if child.returncode != expected:
        raise RuntimeError(f"{mode}/{phase}: {child.returncode}\n{child.stderr[-4000:]}")
    if expected == 0:
        row = next(line for line in child.stdout.splitlines() if line.startswith("FIXTURE:"))
        return json.loads(row.removeprefix("FIXTURE:"))


def compare():
    combined = []
    with tempfile.TemporaryDirectory(prefix="productbrain-job-comparison-") as work:
        for phase in PHASES:
            receipts = []
            for mode, effectfile, table in (("explicit", "jobs.sqlite3", "results"),
                                            ("dbos", "effects.sqlite3", "effects")):
                root = Path(work) / f"{phase}-{mode}"
                root.mkdir()
                started = monotonic()
                run(mode, root, phase)
                first, second = run(mode, root, "resume"), run(mode, root, "resume")
                assert first == second and first["result"] == RESULT
                receipts.append(first["receipt"])
                with closing(sqlite3.connect(root / effectfile)) as cx:
                    assert cx.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
                    attempts = cx.execute("SELECT count(*) FROM attempts").fetchone()[0] if mode == "dbos" else None
                combined.append({"phase": phase, "mode":mode, "seconds":round(monotonic()-started, 3),
                                 "sqlite_bytes":sum(p.stat().st_size for p in root.glob("*.sqlite3")),
                                 "committed_effect_attempts":attempts})
            assert receipts[0] == receipts[1]
    print(json.dumps(combined, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        compare()
    else:
        mode, root, phase = sys.argv[1:]
        process = {"explicit": explicit, "dbos": dbos_sqlite}[mode]
        print("FIXTURE:" + json.dumps(process(Path(root), phase), sort_keys=True))
