"""One disposable cross-layer decision continuity scenario."""
from base64 import b64decode, b64encode
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file, action as evidence
    from .history_clock import Assertion, History
else:
    from draft_store import DraftStore
    from evidence_api import _private_file, action as evidence
    from history_clock import Assertion, History

A = "2026-04-01T00:00:00Z"
B = "2026-04-09T00:00:00Z"
CONTROL = "c" * 32
CASE = "e" * 32
PUBLISHED = b"Guest access does not change paid-editor rights.\r\n"
CHANGED = b"Pilot guests may comment. Paid editors keep edit rights.\r\n"
FILENAME = "continuity-smoke-v1.sqlite3"


def _quote(workspace, ref):
    reply = evidence(workspace,"read_evidence",{"reference":ref,"start_line":1,"end_line":1})
    return b64decode(reply["passage"]["bytes"]) if reply["state"] == "passage" else None


def _attach(workspace, raw, prior=None):
    reply = evidence(workspace,"add_evidence",{"caption":"Policy.md","replaces":prior,
                    "bytes":b64encode(raw).decode("ascii")})
    if reply["state"] != "added":
        raise ValueError("An exact source could not be attached.")
    return reply["reference"]


def prepare(workspace):
    with closing(DraftStore(_private_file(Path(workspace),"drafts-v1.sqlite3"))) as drafts:
        current = drafts.initial()
        product, identity = current["product"],current["draft"]
        first = drafts.save(product,identity,current["revision"],{
            "title":"Guest permissions","active_case":CASE,
            "cases":[{"id":CASE,"name":"Guest access","condition":"Pilot only","outcome":"Guest view"},
                     {"id":CONTROL,"name":"Paid editor","condition":"Already paid","outcome":"Retain edit rights"}],
        })
        old_draft = drafts.read(product,identity,first["revision"])
        old = _attach(workspace,PUBLISHED)
        candidate = deepcopy(old_draft["body"])
        candidate["cases"][0].update(name="Pilot guest comments",outcome="Guest can comment")
        # A write error must not change the head or the recoverable old body.
        # This trigger is scoped to this disposable fixture and is removed even
        # when the simulated save unexpectedly does not fail.
        with closing(sqlite3.connect(_private_file(Path(workspace),"drafts-v1.sqlite3"),isolation_level=None)) as db:
            db.execute("""CREATE TRIGGER continuity_smoke_failure BEFORE INSERT ON draft_revisions
                          BEGIN SELECT RAISE(ABORT,'disposable write failure'); END""")
            try:
                try:
                    drafts.save(product,identity,first["revision"],candidate)
                except sqlite3.IntegrityError:
                    pass
                else:
                    raise ValueError("The write failure did not stop the edit.")
            finally:
                db.execute("DROP TRIGGER continuity_smoke_failure")
        if drafts.read(product,identity)!=old_draft:
            raise ValueError("Failed save changed the working revision.")
        next_draft = drafts.save(product,identity,first["revision"],candidate)
        amendment = _attach(workspace,CHANGED,old)
        path = _private_file(Path(workspace),FILENAME)
        with closing(sqlite3.connect(path,isolation_level=None)) as db:
            stamps=iter((A,B))
            history = History(db,clock=lambda:next(stamps))
            db.execute("BEGIN IMMEDIATE")
            with db:
                db.execute("""CREATE TABLE continuity_manifest
                           (product TEXT,draft TEXT,previous INTEGER,current INTEGER,original TEXT,changed TEXT)""")
                history.append(Assertion(product,"guest","policy-original","all",old,A,None,"open"))
                history.append(Assertion(product,"guest","policy-pilot","pilot",amendment,B,None,
                                         "open",supersedes="policy-original"))
                db.execute("INSERT INTO continuity_manifest VALUES (?,?,?,?,?,?)",
                           (product,identity,first["revision"],next_draft["revision"],old,amendment))
        return {"state":"continuity_ready","old":first["revision"],"new":next_draft["revision"]}


def restore(workspace):
    path = _private_file(Path(workspace),FILENAME)
    if not path.exists():
        return {"state":"unavailable"}
    with closing(sqlite3.connect(path,isolation_level=None)) as db:
        product, draft, old_rev, new_rev, original, changed = db.execute(
            "SELECT * FROM continuity_manifest").fetchone()
        history = History(db)
        past = history.view(product,"guest","pilot",at=B,known=A)
        now = history.view(product,"guest","pilot",at=B,known=B)
        original_scope = history.view(product,"guest","general",at=B,known=B)
    with closing(DraftStore(_private_file(Path(workspace),"drafts-v1.sqlite3"))) as drafts:
        earlier, current = drafts.read(product,draft,old_rev),drafts.read(product,draft)
    before, after = earlier["body"]["cases"],current["body"]["cases"]
    changed_outcomes = [a["id"] for a,b in zip(after,before,strict=True) if a["outcome"]!=b["outcome"]]
    return {"state":"continuity_reopened","stable_draft":current["revision"]==new_rev and
            current["body"]["active_case"]==CASE and before[0]["id"]==after[0]["id"]==CASE,
            "changed_once":changed_outcomes==[CASE] and before[0]["name"]!="Pilot guest comments"
                            and after[0]["name"]=="Pilot guest comments",
            "control":before[1]==after[1] and after[1]["outcome"]=="Retain edit rights",
            "original_bytes":_quote(workspace,original)==PUBLISHED,
            "new_bytes":_quote(workspace,changed)==CHANGED,
            "prior_policy":[r["revision"] for r in past["applicable"]]==["policy-original"] and
                           [r["revision"] for r in original_scope["applicable"]]==["policy-original"] and
                           [r["revision"] for r in now["applicable"]]==["policy-pilot"]}


def action(workspace, phase, *, enabled=False):
    if not enabled or phase not in ("prepare","restore"):
        return {"state":"unavailable"}
    try:
        return prepare(workspace) if phase == "prepare" else restore(workspace)
    except (TypeError, ValueError, OSError, sqlite3.Error):
        return {"state":"unavailable"}
