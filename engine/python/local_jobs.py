"""Small durable job store for local, side-effect-free investigation work.

The only supported effect is the local result inserted atomically with its
receipt. Never use this store to promise exactly-once remote side effects.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import time


_SCHEMA = (
    """CREATE TABLE jobs (
       id TEXT PRIMARY KEY, body TEXT NOT NULL, digest TEXT NOT NULL,
       state TEXT NOT NULL CHECK (state IN ('pending','leased','done','cancelled','failed')),
       ready INTEGER NOT NULL, fence INTEGER NOT NULL DEFAULT 0, expires INTEGER,
       CHECK ((state='leased') = (expires IS NOT NULL)))""",
    """CREATE TABLE results (
       job TEXT PRIMARY KEY REFERENCES jobs(id), input_digest TEXT NOT NULL,
       result TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE)""",
)
_ID = re.compile(r"[a-z0-9-]{8,80}\Z")
_ATTEMPTS = 4
_MAX_BYTES = 16 * 1024


class JobUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class Lease:
    job: str
    fence: int
    expires: int
    input_digest: str
    body: dict


def _body(value):
    if not isinstance(value, dict):
        raise ValueError("Expected a job object.")
    encoded = json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    if len(encoded) > _MAX_BYTES:
        raise ValueError("Job value exceeds the local limit.")
    return encoded


@contextmanager
def _transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class LocalJobs:
    def __init__(self, db, now=None):
        self.db = db
        self.now = now or (lambda: time.time_ns() // 1_000_000)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        with _transaction(db):
            version = db.execute("PRAGMA user_version").fetchone()[0]
            objects = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            if version == 0 and not objects:
                for schema in _SCHEMA:
                    db.execute(schema)
                db.execute("PRAGMA user_version=1")
            elif version != 1 or objects != {"jobs", "results"}:
                raise JobUnavailable("Unrecognized local job store; leave it unchanged.")

    def enqueue(self, ident, value):
        if not isinstance(ident, str) or not _ID.fullmatch(ident):
            raise ValueError("Expected a valid work identifier.")
        body = _body(value)
        digest = sha256(body.encode("ascii")).hexdigest()
        with _transaction(self.db):
            existing = self.db.execute("SELECT digest FROM jobs WHERE id=?", (ident,)).fetchone()
            if existing is None:
                self.db.execute("INSERT INTO jobs (id,body,digest,state,ready) VALUES (?,?,?,'pending',?)",
                                (ident, body, digest, self.now()))
            elif existing != (digest,):
                raise JobUnavailable("The identifier already belongs to different work.")
        return digest

    def claim(self, ident, lease_ms=15_000):
        if type(lease_ms) is not int or not 10 <= lease_ms <= 60_000:
            raise ValueError("Invalid local lease.")
        with _transaction(self.db):
            now = self.now()
            self.db.execute(
                """UPDATE jobs SET state='failed',expires=NULL WHERE id=? AND state='leased'
                   AND expires<=? AND fence>=?""", (ident, now, _ATTEMPTS),
            )
            row = self.db.execute(
                """UPDATE jobs SET state='leased',fence=fence+1,expires=? WHERE id=?
                   AND ((state='pending' AND ready<=?) OR (state='leased' AND expires<=?))
                   AND fence<? RETURNING fence,expires,digest,body""",
                (now + lease_ms, ident, now, now, _ATTEMPTS),
            ).fetchone()
            if row is None:
                return None
            fence, expires, digest, raw = row
            if sha256(raw.encode("ascii")).hexdigest() != digest:
                raise JobUnavailable("The saved job input no longer matches its digest.")
            return Lease(ident, fence, expires, digest, json.loads(raw))

    def retry(self, lease):
        with _transaction(self.db):
            now = self.now()
            delay = min(30_000, 250 * (2 ** (lease.fence - 1)))
            state = "failed" if lease.fence >= _ATTEMPTS else "pending"
            cursor = self.db.execute(
                """UPDATE jobs SET state=?,ready=?,expires=NULL WHERE id=? AND fence=?
                   AND digest=? AND state='leased' AND expires=? AND expires>?""",
                (state, now + delay, lease.job, lease.fence, lease.input_digest, lease.expires, now),
            )
            if cursor.rowcount != 1:
                raise JobUnavailable("This lease no longer has authority.")

    def complete(self, lease, value, *, before_commit=None):
        result = _body(value)
        receipt = sha256((lease.job + ":" + lease.input_digest + ":" + result).encode("ascii")).hexdigest()
        with _transaction(self.db):
            cursor = self.db.execute(
                """UPDATE jobs SET state='done',expires=NULL WHERE id=? AND fence=? AND digest=?
                   AND state='leased' AND expires=? AND expires>?""",
                (lease.job, lease.fence, lease.input_digest, lease.expires, self.now()),
            )
            if cursor.rowcount != 1:
                raise JobUnavailable("This lease no longer has authority.")
            self.db.execute("INSERT INTO results VALUES (?,?,?,?)",
                            (lease.job, lease.input_digest, result, receipt))
            if before_commit is not None:
                before_commit()
            if self.now() >= lease.expires:
                raise JobUnavailable("This lease no longer has authority.")
        return receipt

    def recover(self, ident):
        row = self.db.execute(
            """SELECT results.input_digest,results.result,results.receipt FROM results
               JOIN jobs ON jobs.id=results.job WHERE jobs.id=? AND jobs.state='done' AND jobs.digest=results.input_digest""",
            (ident,),
        ).fetchone()
        if row is None:
            return None
        digest, result, receipt = row
        if sha256((ident + ":" + digest + ":" + result).encode("ascii")).hexdigest() != receipt:
            raise JobUnavailable("The saved result no longer matches its receipt.")
        return {"job": ident, "input_digest": digest, "result": json.loads(result), "receipt": receipt}

    def describe(self, ident):
        """Return one exact input to an already authorized internal consumer."""
        if not isinstance(ident, str) or not _ID.fullmatch(ident):
            raise JobUnavailable("Work is unavailable.")
        found = self.db.execute(
            "SELECT body,digest,state FROM jobs WHERE id=?", (ident,)).fetchone()
        if found is None:
            return None
        raw, digest, state = found
        if sha256(raw.encode("ascii")).hexdigest() != digest:
            raise JobUnavailable("The saved job input no longer matches its digest.")
        return {"job": ident, "input": json.loads(raw), "input_digest": digest, "state": state}

    def drain(self):
        """Cancel remaining work and keep bounded descriptions available to the owner."""
        with _transaction(self.db):
            self.db.execute("UPDATE jobs SET state='cancelled',expires=NULL WHERE state IN ('pending','leased')")

    def export_descriptions(self, after="", limit=50):
        if not isinstance(after, str) or len(after) > 80 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid export page.")
        return [
            {"job": ident, "input": json.loads(body), "input_digest": digest, "state": state}
            for ident, body, digest, state in self.db.execute(
                "SELECT id,body,digest,state FROM jobs WHERE id>? ORDER BY id LIMIT ?", (after, limit)
            )
        ]
