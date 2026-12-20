"""Marker-only installed History Lens replay over real local SQLite stores."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file
    from .evidence_store import DamagedRevision, EvidenceStore, InvalidLocator, MissingRevision
    from .history_clock import Assertion, History
    from .history_lens import HistoryLens, HistoryScope
else:
    from evidence_api import _private_file
    from evidence_store import DamagedRevision, EvidenceStore, InvalidLocator, MissingRevision
    from history_clock import Assertion, History
    from history_lens import HistoryLens, HistoryScope

PRODUCT = "a" * 32
EARLY = "2026-04-01T00:00:00Z"
LATE = "2026-04-09T00:00:00Z"
NOW = "2026-04-12T00:00:00Z"
MEMO = b"Backdated April 1\r\nPilot guests only.\r\n"
AUTHORITY = {
    "pilot": ("r1", "r2", "r3", "r4"),
    "general": ("r1",),
    "restricted-pilot": ("r1",),
}


def _seed(db):
    recorded = EARLY
    history = History(db, clock=lambda: recorded)
    sources = EvidenceStore(db)
    if history.exact(PRODUCT, "invitations", "r1") is not None:
        return history, sources

    inputs = [
        ("r1", "all", b"Early rule\r\nEarlier invitations retain access.\r\n", "open", None),
        ("r2", "pilot", MEMO, "open", "r1"),
        ("r3", "pilot", b"Timing not established.\r\n", "unknown", None),
        ("r4", "pilot", b"Competing pilot rule remains unresolved.\r\n", "open", None),
        ("denied", "pilot", b"Non-exposable synthetic correction.\r\n", "open", "r2"),
        ("internal", "internal", b"Other cohort, not eligible.\r\n", "open", None),
    ]
    citations = [(revision, cohort, sources.ingest(PRODUCT, revision + ".md", raw), end, supersedes)
                 for revision, cohort, raw, end, supersedes in inputs]
    db.execute("BEGIN IMMEDIATE")
    with db:
        # Recheck idempotency under the history write transaction.
        if history.exact(PRODUCT, "invitations", "r1") is None:
            for revision, cohort, citation, end, predecessor in citations:
                recorded = EARLY if revision == "r1" else LATE
                memo = revision == "r2"
                history.append(Assertion(PRODUCT,"invitations",revision,cohort,citation,EARLY,None,end,
                                         document_at=EARLY if memo else None,
                                         receiver="Named fixture reviewer" if memo else None,
                                         received_at=LATE if memo else None,supersedes=predecessor))
    return history, sources


def action(workspace, value, *, enabled=False):
    invalid = {"state":"unavailable"}
    if not enabled or not isinstance(value, dict) or type(value.get("scope")) is not str:
        return invalid
    group = value["scope"]
    if group not in AUTHORITY or type(value.get("enabled")) is not bool:
        return invalid
    operation = value.get("operation")
    required = {
        "snapshot": {"effective", "recorded"},
        "later": {"recorded"},
        "exact": {"revision"},
        "source": {"revision", "citation"},
    }
    if type(operation) is not str or operation not in required or set(value) != required[operation] | {"operation","scope","enabled"}:
        return invalid
    try:
        filename = _private_file(Path(workspace), "history-lens-ui-fixture-v1.sqlite3")
        with closing(sqlite3.connect(filename, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            history, evidence = _seed(db)
            cohort = "general" if group == "general" else "pilot"
            lens = HistoryLens(history, HistoryScope(PRODUCT, "invitations", cohort),
                               allowed_revisions=AUTHORITY[group], enabled=value["enabled"])
            scope = {"workspace":"marked-history-replay","product":PRODUCT,"feature":"invitations",
                     "cohort":cohort,"authorityEpoch":"history-ui-" + group}
            if operation == "snapshot":
                result = lens.snapshot(at=value["effective"], known=value["recorded"])
            elif operation == "later":
                result = lens.corrections_after(cutoff=value["recorded"], now=NOW)
            else:
                result = lens.exact(value["revision"], now=NOW)
                if operation == "source":
                    # Authorize exact revision FIRST, then bind the expected
                    # citation. A forged locator cannot invoke a bytes read.
                    if result["state"] != "exact" or result["row"]["citation"] != value["citation"]:
                        return invalid
                    passage = evidence.passage(PRODUCT, result["row"]["citation"], None, None)
                    if passage["reference"] != value["citation"]:
                        return invalid
                    result = {"state":"source", "revision":result["row"]["revision"],
                              "citation":passage["reference"], "text":passage["raw"].decode("utf-8","strict")}
            return {**result,"scope":scope} if result["state"] != "unavailable" else invalid
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, DamagedRevision, InvalidLocator, MissingRevision):
        return invalid
