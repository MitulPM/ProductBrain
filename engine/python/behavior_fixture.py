"""Marker-gated fixture at the installed workspace boundary, not a product API."""
from contextlib import closing
from dataclasses import asdict, replace
import json
from pathlib import Path
import sqlite3

if __package__:
    from .behavior_contract import Behavior, Situation, assess, feature_reports
    from .evidence_api import _private_file
else:
    from behavior_contract import Behavior, Situation, assess, feature_reports
    from evidence_api import _private_file

_GUEST = Behavior("relay", "comments", "guest-access", "v8", "comment", "thread", "guest",
                  "single", "pilot", ("new_invite", "accepted"), "guest_may_comment",
                  ("enterprise",), ("no_paid_seat", "no_edit"),
                  (("paid_editor", "retain_edit_rights"),), ("approval-v8",))
_CASE = Situation("relay", "comments", "comment", "thread", "guest", "single",
                  ("pilot",), ("new_invite", "accepted"))
_REPORTS = (replace(_GUEST, revision="v1", outcome="can_comment", evidence=("report-a",)),
            replace(_GUEST, revision="v2", outcome="cannot_comment", evidence=("report-b",)))
_PATH = "model-behavior-smoke-v1.sqlite3"


def _decode(raw):
    item = json.loads(raw)
    for name in ("conditions", "exclusions", "forbidden", "evidence"):
        item[name] = tuple(item[name])
    item["controls"] = tuple(tuple(pair) for pair in item["controls"])
    return Behavior(**item)


def action(workspace, mode, *, enabled=False):
    if not enabled or mode not in ("explicit", "raw"):
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), _PATH)
        if mode == "raw" and not path.exists():
            return {"state":"unavailable"}
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if mode == "explicit":
                db.execute("BEGIN IMMEDIATE")
                with db:
                    db.execute("""CREATE TABLE IF NOT EXISTS behavior_smoke (
                                  revision TEXT PRIMARY KEY, raw TEXT NOT NULL)""")
                    for item in (*_REPORTS, _GUEST):
                        raw = json.dumps(asdict(item), sort_keys=True, separators=(",", ":"))
                        db.execute("INSERT OR IGNORE INTO behavior_smoke VALUES (?,?)", (item.revision, raw))
            stored = dict(db.execute("SELECT revision,raw FROM behavior_smoke").fetchall())
        if set(stored) != {"v1", "v2", "v8"}:
            return {"state":"unavailable"}
        reports = tuple(_decode(stored[rev]) for rev in ("v1", "v2"))
        rule = _decode(stored["v8"])
        view = feature_reports("relay", "comments", reports, rule, _CASE, mode=mode)
        omit = feature_reports("relay", "comments", reports, rule, replace(_CASE, cohorts=()), mode=mode)
        result = {"state":"behavior_fixture", "mode":mode, "reports":view["reports"],
                  "stored":stored, "exception":view["exception"]["state"],
                  "outside":omit["exception"]["state"]}
        if mode == "explicit":
            guest = assess(rule, _CASE)
            reminder = replace(rule, action="cancel", object="reminder", extent="next")
            next_item = replace(_CASE, action="cancel", object="reminder", extent="next")
            result.update(
                guest=guest["outcome"] == "guest_may_comment" and "no_paid_seat" in guest["forbidden"],
                enterprise=assess(rule, replace(_CASE, cohorts=("pilot","enterprise")))["state"] == "unknown",
                editor=assess(rule, replace(_CASE, actor="paid_editor"))["outcome"] == "retain_edit_rights",
                unknown=assess(rule, replace(_CASE, cohorts=None))["state"] == "unknown",
                all_vs_unspecified=(assess(replace(rule, cohort="all"), replace(_CASE, cohorts=()))["state"] == "applies"
                                    and assess(replace(rule, cohort=None), _CASE)["state"] == "unknown"),
                next_only=(assess(reminder, next_item)["state"] == "applies"
                           and assess(reminder, replace(next_item, extent="series"))["state"] == "inapplicable"
                           and assess(reminder, replace(next_item, object="subscription"))["state"] == "inapplicable"),
            )
        return result
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return {"state":"unavailable"}
