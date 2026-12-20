"""Disposable investigation receipt through the real workspace owner."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file
    from .local_jobs import JobUnavailable, LocalJobs
else:
    from evidence_api import _private_file
    from local_jobs import JobUnavailable, LocalJobs

FIXTURE_ID = "fixture-guest-comment"


def action(workspace, value):
    if value not in ("commit", "reopen"):
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), "fixture-jobs-v1.sqlite3")
        if value == "reopen" and not path.exists():
            return {"state":"unavailable"}
        with closing(sqlite3.connect(path, isolation_level=None)) as cx:
            jobs = LocalJobs(cx)
            if value == "commit":
                jobs.enqueue(FIXTURE_ID, {"case":"Guest comments", "evidence":"fixture#text"})
                lease = jobs.claim(FIXTURE_ID)
                if lease is None:
                    return {"state":"unavailable"}
                jobs.complete(lease, {"result":"Existing editors retain access"})
            first, replay = jobs.recover(FIXTURE_ID), jobs.recover(FIXTURE_ID)
            if first is None or first != replay:
                return {"state":"unavailable"}
            return {"state":"job_fixture", "identical":True, "receipt":first["receipt"],
                    "results":cx.execute("SELECT count(*) FROM results").fetchone()[0]}
    except (OSError, sqlite3.Error, JobUnavailable):
        return {"state":"unavailable"}
