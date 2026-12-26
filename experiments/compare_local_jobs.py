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
    path = root / "jobs.sqlite3"
    if phase == "resume":
        if not path.is_file():
            raise RuntimeError("The exact saved explicit job store is missing.")
        # Confirm the recorded job before the LocalJobs constructor could
        # initialize an empty store. Recovery must not repair missing work.
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as existing:
            if existing.execute("SELECT id,body,digest FROM jobs WHERE id=?", (IDENT,)).fetchone()!=(
                    IDENT,_body(INPUT),sha256(_body(INPUT).encode("ascii")).hexdigest()):
                raise RuntimeError("The exact saved explicit job is missing or differs.")
    with closing(sqlite3.connect(path, isolation_level=None)) as cx:
        jobs = LocalJobs(cx, now=lambda: 150 if phase == "resume" else 100)
        if phase == "resume":
            saved = jobs.describe(IDENT)
            digest = sha256(_body(INPUT).encode("ascii")).hexdigest()
            if not saved or saved["input"] != INPUT or saved["input_digest"] != digest:
                raise RuntimeError("The exact saved explicit job is missing or differs.")
        else:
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


def require_isolated_network():
    # Qualification only: never launch the comparative runtime in a network
    # namespace with physical or virtual network devices or an IPv4 route.
    if sys.platform != "linux":
        raise RuntimeError("Comparative DBOS qualification requires isolated Linux.")
    interfaces=[line.split(":",1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:] if ":" in line]
    if interfaces != ["lo"] or Path("/proc/net/route").read_text().splitlines()[1:]:
        raise RuntimeError("Comparative DBOS qualification requires loopback-only networking.")


def dbos_sqlite(root, phase):
    require_isolated_network()
    from dbos import DBOS, SetWorkflowID

    effect_path = root / "effects.sqlite3"
    system_path = root / "workflow.sqlite3"
    if phase == "resume":
        if not effect_path.is_file() or not system_path.is_file():
            raise RuntimeError("The exact saved DBOS workflow/effect stores are missing.")
    else:
        # Set up an empty local effect journal before starting either crash
        # boundary. A new runtime must not invent these on recovery.
        with closing(sqlite3.connect(effect_path)) as cx, cx:
            cx.execute("CREATE TABLE effects (job TEXT PRIMARY KEY,input_digest TEXT,result TEXT,receipt TEXT)")
            cx.execute("CREATE TABLE attempts (job TEXT)")

    @DBOS.step()
    def effect(value):
        if phase == "after-claim":
            os._exit(EXIT)
        digest = sha256(_body(value).encode()).hexdigest()
        result = _body(RESULT)
        receipt = sha256((IDENT + ":" + digest + ":" + result).encode()).hexdigest()
        with closing(sqlite3.connect(effect_path.as_uri() + "?mode=rw", uri=True)) as cx:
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
        if value != INPUT:
            raise RuntimeError("Recovered DBOS workflow input differs from the fixture.")
        # DBOS has persisted the workflow before executing this body. Its
        # pre-effect-step boundary corresponds to the explicit candidate's
        # enqueue-before-local-claim boundary, not DBOS's internal lease.
        if phase == "before-claim":
            os._exit(EXIT)
        return effect(value)

    DBOS(config={"name":"productbrain-fixture", "application_version":"fixture-v1",
                 "system_database_url":f"sqlite:///{system_path}",
                 "enable_otlp":False, "console_log_level":"CRITICAL",
                 "run_migrations":phase != "resume"})
    DBOS.launch()
    try:
        if phase == "resume":
            # Startup recovers local PENDING workflows. Retrieve only the
            # existing ID; never re-submit input or create missing work.
            return DBOS.retrieve_workflow(IDENT, existing_workflow=True).get_result()
        with SetWorkflowID(IDENT):
            return investigation(INPUT)
    finally:
        DBOS.destroy()


def run(mode, root, phase):
    # Never inherit configured cloud credentials or tracing destinations.
    with tempfile.TemporaryDirectory(prefix="pb-job-child-home-") as home:
        env = {"PATH":"/usr/bin:/bin","HOME":home,"PYTHONUNBUFFERED":"1",
               "PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1"}
        child = subprocess.run([sys.executable, __file__, mode, str(root), phase],
                               cwd=root, env=env, text=True, capture_output=True, timeout=25)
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
