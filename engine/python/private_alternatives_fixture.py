"""Disposable local what-if boundary; synthetic accepted bytes are not workspace policy."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
import stat

if __package__:
    from .behavior_contract import Behavior, Situation
    from .private_alternatives import AcceptedBase, Alternatives, Change, ModelOption, SimulationCase
else:
    from behavior_contract import Behavior, Situation
    from private_alternatives import AcceptedBase, Alternatives, Change, ModelOption, SimulationCase

_SCOPE = ("fixture-workspace", "fixture-owner", "fixture-firline", "guest-comments")
_EXPIRY = 1800000000
_RULE = Behavior(*_SCOPE[2:], "invitation-rule", "accepted-1", "open-invitation", "document", "guest",
                 "single", "all", (), "Read only", (), ("paid-seat",),
                 (("paid-editor", "Keep editing access"),), ("fixture-policy#text",))
_GUEST = Situation(*_SCOPE[2:], "open-invitation", "document", "guest", "single", ("guest",), ())
_CASES = (
    SimulationCase("new-guest", _GUEST),
    SimulationCase("enterprise", replace(_GUEST, cohorts=("guest", "enterprise"))),
    SimulationCase("offline", replace(_GUEST, cohorts=None)),
    SimulationCase("paid-editor", replace(_GUEST, actor="paid-editor", cohorts=("paid",)), True),
    SimulationCase("bulk-invite", replace(_GUEST, extent="series")),
)
_OPTIONS = (ModelOption("Read only", ()), ModelOption("Can comment", ("comment",)))
_ORIGINAL = (b'{"fixture":"accepted-1","effect":"read only"}\n',
             b'fixture-only\x00accepted-1\n',
             b'Guest commenting must not add a paid seat.\r\n')
_UNAVAILABLE = {"state":"unavailable"}


def _safe_db(workspace, create):
    path = Path(workspace) / "private-alternatives-fixture-v1.sqlite3"
    try:
        info = path.lstat()
    except FileNotFoundError:
        if create:
            return path
        raise
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError("Fixture store unavailable.")
    return path


def _fingerprints(original):
    return tuple(sha256(raw).hexdigest() for raw in original)


def action(workspace, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("action"), str):
        return _UNAVAILABLE
    step = payload["action"]
    keys = {"action", "offered"} if step == "discard" else {"action"}
    if set(payload) != keys or step not in ("start", "before", "expire", "preview", "export", "discard", "reopen"):
        return _UNAVAILABLE
    try:
        with closing(sqlite3.connect(_safe_db(workspace, step == "start"))) as db:
            if step == "start":
                with db:
                    db.execute("""CREATE TABLE IF NOT EXISTS what_if_original (slot INTEGER PRIMARY KEY CHECK(slot=1),
                                  decision BLOB NOT NULL, receipt BLOB NOT NULL, evidence BLOB NOT NULL)""")
                    db.execute("""CREATE TABLE IF NOT EXISTS what_if_run (slot INTEGER PRIMARY KEY CHECK(slot=1),
                                  first TEXT NOT NULL, second TEXT NOT NULL, start_decision TEXT NOT NULL,
                                  start_receipt TEXT NOT NULL, start_evidence TEXT NOT NULL)""")
                    db.execute("INSERT OR IGNORE INTO what_if_original VALUES (1,?,?,?)", _ORIGINAL)

            def original():
                return db.execute("SELECT decision,receipt,evidence FROM what_if_original WHERE slot=1").fetchone()

            initial = original()
            if initial is None or initial != _ORIGINAL:
                return _UNAVAILABLE
            owner = object()

            def load_base(scope):
                if scope != _SCOPE:
                    return None
                decision, receipt, _ = original()
                return AcceptedBase(*_SCOPE[:2], _RULE, _CASES, decision, receipt, _OPTIONS)

            model = Alternatives(db, _SCOPE, owner, load_base)
            stored = db.execute("""SELECT first,second,start_decision,start_receipt,start_evidence
                                FROM what_if_run WHERE slot=1""").fetchone()
            if stored is None and step == "start":
                digest = load_base(_SCOPE).digest
                first = model.fork(owner, digest, Change("Guest comments", "guest", "Can comment",
                                                          ("enterprise",), "single", _EXPIRY))["variant"]
                second = model.fork(owner, digest, Change("Guest reading only", "guest", "Read only",
                                                           ("enterprise",), "single", _EXPIRY))["variant"]
                stored = (first, second, *_fingerprints(initial))
                with db:
                    db.execute("INSERT INTO what_if_run VALUES (1,?,?,?,?,?)", stored)
            if stored is None:
                return _UNAVAILABLE
            first, second, *saved = stored
            if tuple(saved) != _fingerprints(original()):
                return _UNAVAILABLE
            if step in ("start", "before", "expire"):
                result = model.compare(owner, first, second, at=_EXPIRY if step == "expire" else _EXPIRY-1)
                return {"state":"what_if_fixture", "comparison":result} if result["state"] == "variant_comparison" else _UNAVAILABLE
            if step == "preview":
                return model.preview(owner, first, at=_EXPIRY-1, selected=("new-guest",))
            if step == "export":
                return model.export(owner, first)
            if step == "discard":
                result = model.discard(owner, first, offered=payload["offered"])
                if result["state"] != "discarded" or tuple(saved) != _fingerprints(original()):
                    return _UNAVAILABLE
                return {"state":"what_if_discarded", "original_unchanged":True,
                        "surviving":model.simulate(owner, second, at=_EXPIRY-1)}
            discarded = model.simulate(owner, first, at=_EXPIRY-1) == _UNAVAILABLE
            survived = model.simulate(owner, second, at=_EXPIRY-1).get("state") == "simulated"
            if not discarded or not survived or tuple(saved) != _fingerprints(original()):
                return _UNAVAILABLE
            return {"state":"what_if_reopened", "a_absent":True, "b_survived":True,
                    "decision_unchanged":True, "receipts_unchanged":True, "evidence_unchanged":True}
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
        return _UNAVAILABLE
