"""Manual investigation handoff from exactly one saved draft case."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from time import time_ns

if __package__:
    from .context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from .draft_store import DraftStore
    from .local_jobs import JobUnavailable, LocalJobs
else:
    from context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from draft_store import DraftStore
    from local_jobs import JobUnavailable, LocalJobs

QUESTION = ("Find the most consequential gap in this case and name one behavior that should stay unchanged. "
            "If there is no gap, say so. Treat the draft as context, not approval.")
MAX_MANUAL = 12000
STORE = "investigation-jobs-v1.sqlite3"


def _file(workspace, name):
    file = Path(workspace) / name
    if file.is_symlink() or (file.exists() and not file.is_file()):
        raise OSError("The local store is unavailable.")
    return file


def _selection(value):
    return (isinstance(value, dict) and value.keys() == {"case", "draft", "product", "revision"}
            and type(value["revision"]) is int and 1 <= value["revision"] < (1 << 63)
            and all(isinstance(value[key], str) and len(value[key]) == 32
                    and all(c in "0123456789abcdef" for c in value[key])
                    for key in ("case", "draft", "product")))


def prepare(workspace, value):
    if not _selection(value):
        return {"state": "invalid"}
    try:
        path = _file(workspace, "drafts-v1.sqlite3")
        if not path.is_file():
            return {"state": "conflict"}
        with closing(DraftStore(path)) as draft:
            live = draft.read(value["product"], value["draft"])
        if live is None or live["revision"] != value["revision"]:
            return {"state": "conflict"}
        case = next((case for case in live["body"]["cases"] if case["id"] == value["case"]), None)
        if case is None or not case["condition"].strip() or not case["name"].strip():
            return {"state": "incomplete"}
        scope = Scope(value["product"], value["case"], str(value["revision"]))
        ref = f'draft:{value["draft"]}:{value["revision"]}#text'
        outcome = case["outcome"] if case["outcome"] is not None else "Not decided."
        wording = (f'Draft: {live["body"]["title"]}\nCase: {case["name"]}\n'
                   f'When: {case["condition"]}\nExpected: {outcome}')
        rows = (Line("saved-case", scope.product, scope.cohort, scope.revision, "case", wording, (ref,)),
                Line("question", scope.product, scope.cohort, scope.revision, "open-question", QUESTION))
        wire = assemble(scope, ("saved-case", "question"), (), rows, frozenset({("saved-case", ref)}), MAX_MANUAL)
        digest = json.loads(wire)["digest"]
        packet = markdown_view(wire)
        if len(packet.encode("utf-8")) > MAX_MANUAL:
            return {"state": "too_large"}
        # The description retains exact saved-case provenance and digest, not
        # a second copy of the private draft or a payload runnable by an agent.
        body = {"selection": value, "question": QUESTION, "packet_digest": digest, "destination": "manual"}
        ident = f"investigation-{digest}"
        with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
            receipt = LocalJobs(db).enqueue(ident, body)
        return {"state": "prepared", "id": ident, "receipt": receipt, "packet": packet,
                "case": case["name"], "question": QUESTION, "revision": value["revision"]}
    except PacketBudget:
        return {"state": "too_large"}
    except (PacketUnavailable, JobUnavailable, OSError, sqlite3.Error, TypeError, ValueError):
        return {"state": "unavailable"}


def exercise(workspace):
    """Synthetic receipt replay, never reachable through the renderer."""
    path = _file(workspace, "drafts-v1.sqlite3")
    with closing(DraftStore(path)) as draft:
        record = draft.initial()
    selection = {"case": record["body"]["active_case"], "draft": record["draft"],
                 "product": record["product"], "revision": record["revision"]}
    initial = prepare(workspace, selection)
    repeated = prepare(workspace, selection)
    if initial.get("state") != "prepared" or initial != repeated:
        return {"state": "unavailable"}
    now = [time_ns() // 1_000_000 + 1]
    ident = initial["id"]
    with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
        jobs = LocalJobs(db, lambda: now[0])
        lease = jobs.claim(ident, 10)
        if lease is None:
            return {"state": "unavailable"}
        now[0] += 10
    with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
        jobs = LocalJobs(db, lambda: now[0])
        reclaimed = jobs.claim(ident, 10)
        if reclaimed is None:
            return {"state": "unavailable"}
        try:
            jobs.complete(lease, {"finding": "Old disconnected result"})
            return {"state": "unavailable"}
        except JobUnavailable:
            pass
        receipt = jobs.complete(reclaimed, {"finding": "No finding"})
        refused = 0
        for _ in range(2):
            try:
                jobs.complete(reclaimed, {"finding": "No finding"})
            except JobUnavailable:
                refused += 1
        result = jobs.recover(ident)
    with closing(DraftStore(path)) as draft:
        unchanged = draft.initial() == record
    return {"state": "investigation_fixture", "same_id": initial == repeated,
            "local_receipt": bool(result and result["receipt"] == receipt),
            "replay_refused": refused == 2, "unchanged": unchanged,
            "scope": "This preview has not been sent" in initial["packet"]}
