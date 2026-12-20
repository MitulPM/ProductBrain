"""Disposable test of both clocks and the existing exact evidence path."""
from base64 import b64decode, b64encode
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file, action as evidence
    from .history_clock import Assertion, History
    from .history_lens_fixture import action as lens_fixture
else:
    from evidence_api import _private_file, action as evidence
    from history_clock import Assertion, History
    from history_lens_fixture import action as lens_fixture

EARLY = "2026-04-01T00:00:00Z"
LATE = "2026-04-09T00:00:00Z"
NOW = "2026-04-12T00:00:00Z"
ORIGINAL = b"April rule\r\nEarlier invitations retain access.\r\n"
MEMO = b"Backdated April 1\r\nPilot guests only.\r\n"
FILENAME = "history-clocks-smoke-v1.sqlite3"


def action(workspace, phase, *, enabled=False):
    if isinstance(phase, dict):
        return lens_fixture(workspace, phase, enabled=enabled)
    if not enabled or phase not in ("import", "reopen"):
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), FILENAME)
        if phase == "reopen" and not path.exists():
            return {"state":"unavailable"}
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            clock = iter((EARLY, LATE, LATE))
            writer = History(db, clock=lambda:next(clock))
            if phase == "import" and writer.exact("relay","invites","v1") is None:
                citations = []
                for title, raw in (("Early rules.md", ORIGINAL), ("Pilot memo.md", MEMO)):
                    result = evidence(workspace, "add_evidence", {
                        "caption":title, "bytes":b64encode(raw).decode("ascii"), "replaces":None,
                    })
                    if result["state"] != "added":
                        return {"state":"unavailable"}
                    citations.append(result["reference"])
                db.execute("BEGIN IMMEDIATE")
                with db:
                    writer.append(Assertion("relay","invites","v1","all",citations[0],EARLY,None,"open"))
                    writer.append(Assertion("relay","invites","v2","pilot",citations[1],EARLY,None,"open",
                                            document_at=EARLY,receiver="product-team",received_at=LATE,
                                            supersedes="v1"))
                    writer.append(Assertion("relay","invites","v3","pilot",citations[1],EARLY,None,"unknown"))
            # Capturing both selectors must not rewrite either original stamp.
            earlier = writer.view("relay","invites","pilot",at=EARLY,known=EARLY)
            pilot = writer.view("relay","invites","pilot",at=NOW,known=NOW)
            general = writer.view("relay","invites","general",at=NOW,known=NOW)
            raw_mode = writer.view("relay","invites","pilot",at=NOW,known=NOW,enabled=False)
            memo = writer.exact("relay","invites","v2")
            original = writer.exact("relay","invites","v1")
        if memo is None or original is None:
            return {"state":"unavailable"}
        passage = evidence(workspace, "read_evidence", {"reference":memo["citation"],
                                                       "start_line":2, "end_line":2})
        if passage["state"] != "passage":
            return {"state":"unavailable"}
        return {"state":"history_fixture",
                "earlier":[r["revision"] for r in earlier["applicable"]],
                "pilot":[r["revision"] for r in pilot["applicable"]],
                "general":[r["revision"] for r in general["applicable"]],
                "unknown":[r["revision"] for r in pilot["unknown"]],
                "open":[r["end_kind"] for r in general["applicable"]],
                "exact":b64decode(passage["passage"]["bytes"]) == b"Pilot guests only.\r\n",
                "stamps":[memo[k] for k in ("document_at","recorded_at","received_at")],
                "receiver":memo["receiver"], "raw":raw_mode["state"],
                "retained_selection":[earlier["applicable"][0]["revision"], original["revision"],
                                      general["applicable"][0]["revision"]]}
    except (OSError, ValueError, sqlite3.Error, KeyError, IndexError):
        return {"state":"unavailable"}
