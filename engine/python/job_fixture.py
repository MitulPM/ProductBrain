"""Disposable investigation receipt through the real workspace owner."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file
    from .local_jobs import JobUnavailable, LocalJobs, _SCHEMA
else:
    from evidence_api import _private_file
    from local_jobs import JobUnavailable, LocalJobs, _SCHEMA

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


SUSPEND_FILE = "fixture-suspend-jobs-v1.sqlite3"
SUSPEND_A, SUSPEND_B = "guest-commit-a", "guest-expire-b"
SUSPEND_INPUT = {"case":"Guest comments", "evidence":"fixture#text"}
SUSPEND_EFFECT = {"result":"Existing editors retain access"}
SUSPEND_ACTIONS = frozenset({"suspend-prepare", "suspend-resume", "suspend-ack", "suspend-reopen"})


class SuspendJobFixture:
    """Existing disposable fixture owner only; never claims actual OS sleep.

    The independent guest controller must prove real suspend between prepare
    and resume. This object keeps the former lease in the SAME owner process,
    and deliberately does not deliver A's receipt until the later ack action.
    No command accepts paths, clocks, leases, inputs or effect bytes.
    """
    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self.phase = "new"
        self._file_id = None
        self._old = self._receipt = None

    @staticmethod
    def _require(value):
        if not value:
            raise JobUnavailable("Disposable recovery boundary unavailable.")

    def _identity(self, path):
        import os, stat
        info = path.lstat()
        self._require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                      and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
        return (info.st_dev, info.st_ino)

    @staticmethod
    def _rows(db):
        return (db.execute("SELECT id,state,fence,expires,digest FROM jobs ORDER BY id").fetchall(),
                db.execute("SELECT job,input_digest,result,receipt FROM results ORDER BY job").fetchall())

    def _readback(self, path):
        # Exact durable inventory only; no schema creation or writes on reopen.
        before = self._identity(path)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            from hashlib import sha256
            import json
            db.execute("PRAGMA trusted_schema=OFF")
            self._require(db.execute("PRAGMA user_version").fetchone() == (1,) and
                          dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))==dict(zip(("jobs","results"),_SCHEMA,strict=True)))
            rows, results = self._rows(db)
            self._require(len(rows)==len(results)==2 and
                          [r[:2] for r in rows]==[(SUSPEND_A,"done"),(SUSPEND_B,"done")] and
                          [r[2:4] for r in rows]==[(1,None),(2,None)] and
                          [r[0] for r in results]==[SUSPEND_A,SUSPEND_B])
            raw=json.dumps(SUSPEND_INPUT,sort_keys=True,separators=(",",":"),ensure_ascii=True)
            expected=sha256(raw.encode("ascii")).hexdigest()
            self._require(db.execute("SELECT id,body FROM jobs ORDER BY id").fetchall()==[(SUSPEND_A,raw),(SUSPEND_B,raw)])
            canonical_effect=json.dumps(SUSPEND_EFFECT,sort_keys=True,separators=(",",":"),ensure_ascii=True)
            for job,digest,result,receipt in results:
                self._require(digest==expected and result==canonical_effect and
                              receipt==sha256((job+":"+digest+":"+result).encode("ascii")).hexdigest())
            self._require(all(r[-1]==expected for r in rows))
            # Use the actual production receipt verifier without initializing a
            # writable store on this read-only, already validated handle.
            jobs=object.__new__(LocalJobs);jobs.db=db
            first,second=jobs.recover(SUSPEND_A),jobs.recover(SUSPEND_B)
            self._require(first==jobs.recover(SUSPEND_A) and second==jobs.recover(SUSPEND_B)
                          and first["receipt"]==results[0][3] and second["receipt"]==results[1][3])
        self._require(self._identity(path)==before)
        return {"state":"suspend_reopened","receipts":[first["receipt"],second["receipt"]],"results":2}

    def __call__(self, value):
        import os, time
        unavailable={"state":"unavailable"}
        if not isinstance(value,str) or value not in SUSPEND_ACTIONS:return unavailable
        try:
            path=_private_file(self.workspace,SUSPEND_FILE)
            if value=="suspend-reopen":
                return self._readback(path) if self.phase in ("new","acked") and path.exists() else unavailable
            if value=="suspend-prepare":
                if self.phase!="new" or path.exists():return unavailable
                self.phase="failed"
                fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
                os.close(fd);self._file_id=self._identity(path)
                with closing(sqlite3.connect(path,isolation_level=None)) as db:
                    jobs=LocalJobs(db);jobs.enqueue(SUSPEND_A,SUSPEND_INPUT);jobs.enqueue(SUSPEND_B,SUSPEND_INPUT)
                    self._a=jobs.claim(SUSPEND_A);self._require(self._a is not None)
                    self._receipt=jobs.complete(self._a,SUSPEND_EFFECT)
                    self._old=jobs.claim(SUSPEND_B);self._require(self._old is not None)
                    self._before=self._rows(db)
                    self._require([r[:2] for r in self._before[0]]==[(SUSPEND_A,"done"),(SUSPEND_B,"leased")] and
                                  len(self._before[1])==1 and self._before[1][0][3]==self._receipt)
                self._require(self._identity(path)==self._file_id)
                self.phase="prepared"
                return {"state":"suspend_prepared","expires":self._old.expires,"fence":self._old.fence}
            if self._file_id is None or self._identity(path)!=self._file_id:return unavailable
            if value=="suspend-resume":
                if self.phase!="prepared" or time.time_ns()//1_000_000<self._old.expires:return unavailable
                self.phase="failed"
                with closing(sqlite3.connect(path,isolation_level=None)) as db:
                    jobs=LocalJobs(db);self._require(self._rows(db)==self._before)
                    def refused(operation):
                        try:operation()
                        except JobUnavailable:return True
                        return False
                    self._require(refused(lambda:jobs.complete(self._a,SUSPEND_EFFECT)) and
                                  refused(lambda:jobs.complete(self._old,SUSPEND_EFFECT)) and refused(lambda:jobs.retry(self._old)))
                    self._require(self._rows(db)==self._before and jobs.claim(SUSPEND_A) is None)
                    new=jobs.claim(SUSPEND_B);self._require(new is not None and new.fence>self._old.fence)
                    self._require(refused(lambda:jobs.complete(self._old,SUSPEND_EFFECT)))
                    jobs.complete(new,SUSPEND_EFFECT)
                exact=self._readback(path);self._require(exact["receipts"][0]==self._receipt)
                self.phase="resumed"
                return {"state":"suspend_resumed","former_denied":True,"fresh_fence":new.fence,"results":2}
            if value=="suspend-ack" and self.phase=="resumed":
                exact=self._readback(path);self._require(exact["receipts"][0]==self._receipt)
                self.phase="acked"
                return {"state":"suspend_acknowledged","receipt":self._receipt}
            return unavailable
        except (OSError,sqlite3.Error,JobUnavailable,TypeError,ValueError,KeyError):
            self.phase="failed"
            return unavailable
