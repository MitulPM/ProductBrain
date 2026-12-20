"""Disposable proof of correlation and stale-answer recovery without a real agent."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .agent_reply import Binding, Replies, ReplyUnavailable, Session
    from .local_jobs import LocalJobs
else:
    from agent_reply import Binding, Replies, ReplyUnavailable, Session
    from local_jobs import LocalJobs


def exercise(workspace):
    try:
        with TemporaryDirectory(prefix="reply-proof-", dir=workspace) as folder:
            return _exercise(Path(folder) / "jobs.sqlite3")
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return {"state":"unavailable"}


def linked(workspace, binding, work):
    try:
        with TemporaryDirectory(prefix="paired-reply-proof-", dir=workspace) as folder:
            return _exercise(Path(folder) / "jobs.sqlite3", binding, work)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return {"state":"unavailable"}


def _exercise(db_path, bind=None, work="reply-case-fixture"):
    if bind is None:
        packet = sha256(b"Synthetic control: guests can comment; no paid seat is added.").hexdigest()
        bind = Binding("owner-initial", "fixture-product", 4, packet, "local-fixture-agent", ("guest-case",))
    access = Session(bind.workspace, bind.product, bind.agent,
                     frozenset({"submit-evidence","read-history","read-request"}), frozenset(bind.cases), 2000)
    current = [bind]
    clock = [1000]

    def wire(lease):
        return {"work":work, "claim":lease.fence, "packet":bind.packet,
                "observations":[{"case":bind.cases[0],"observation":"Synthetic seat check: seat count stayed the same."}]}

    class Interrupted(RuntimeError):
        pass

    def cut():
        raise Interrupted()

    def denied(operation):
        try:
            operation()
        except ReplyUnavailable:
            return True
        return False

    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        jobs = LocalJobs(conn, lambda: clock[0])
        gateway = Replies(jobs, lambda _:current[0])
        gateway.open(work, bind)
        lease = jobs.claim(work, 10)
        try:
            gateway.submit(access, bind, lease, wire(lease), before_commit=cut)
            return {"state":"unavailable"}
        except Interrupted:
            rolled_back = jobs.recover(work) is None
    clock[0] += 10
    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        jobs = LocalJobs(conn, lambda: clock[0])
        gateway = Replies(jobs, lambda _:current[0])
        next_lease = jobs.claim(work, 20)
        old = denied(lambda: gateway.submit(access, bind, lease, wire(lease)))
        wrong = denied(lambda: gateway.submit(access, bind, next_lease, wire(next_lease) | {
            "observations":[{"case":"other-case","observation":"Unselected evidence."}]}))
        restore = denied(lambda: gateway.submit(replace(access, workspace="owner-restored"),
                                                 bind, next_lease, wire(next_lease)))
        approved = denied(lambda: gateway.submit(access, bind, next_lease, wire(next_lease) | {"approval":True}))
        receipt = gateway.submit(access, bind, next_lease, wire(next_lease))
        replays = [gateway.submit(access, bind, next_lease, wire(next_lease)) for _ in range(2)]
        current[0] = replace(bind, revision=bind.revision+1)
        stale = denied(lambda: gateway.submit(access, bind, next_lease, wire(next_lease)))
        history = gateway.history(access, bind, work)
        restricted = denied(lambda: gateway.history(replace(access, cases=frozenset()), bind, work))
        frozen = Replies(jobs, lambda _:current[0], intake=False)
        kept = frozen.request(access, bind, work)
        intake = denied(lambda: frozen.submit(access, bind, next_lease, wire(next_lease)))
        only_one = conn.execute("SELECT count(*) FROM results").fetchone()[0] == 1
    return {"state":"agent_reply_fixture","rolled_back":rolled_back,"crossed":wrong and restore,
            "expired":old,"history":history["state"]=="historical-evidence" and restricted and stale,
            "approval_refused":approved,"rollback":intake and kept["binding"]==bind.describe(),
            "one_effect":only_one and receipt["state"]=="recorded-evidence" and all(
                replay=={"state":"already-recorded","receipt":receipt["receipt"]} for replay in replays)}
