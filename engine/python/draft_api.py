"""The desktop's bounded action handler, reachable only through the private owner."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftConflict, DraftStore, _id, _readonly, _validated_body
else:
    from draft_store import DraftConflict, DraftStore, _id, _readonly, _validated_body


def _compare_saved_case(path, value, *, previous=False):
    keys = {"product", "draft", "revision", "receipt", "case_id"}
    if previous:
        keys.add("mode")
    if not isinstance(value, dict) or value.keys() != keys:
        return {"state": "invalid"}
    try:
        product, draft, receipt, case_id = (_id(value[key]) for key in ("product", "draft", "receipt", "case_id"))
        revision = value["revision"]
        if type(revision) is not int or not 1 <= revision < 1 << 63:
            return {"state": "invalid"}
    except ValueError:
        return {"state": "invalid"}
    try:
        with closing(_readonly(path)) as db:
            if db.execute("PRAGMA user_version").fetchone() != (1,):
                return {"state": "unavailable"}
            row = db.execute(
                """SELECT r.body FROM draft_workspace w
                   JOIN draft_heads h ON h.product=w.product AND h.draft=w.draft
                   JOIN draft_revisions r ON r.product=h.product AND r.draft=h.draft AND r.revision=h.revision
                   WHERE w.slot=1 AND w.product=? AND w.draft=? AND h.revision=? AND r.receipt=?
                     AND length(CAST(r.body AS BLOB)) <= 262144""",
                (product, draft, revision, receipt),
            ).fetchone()
            if row is None:
                return {"state": "stale"}
            body = _validated_body(json.loads(row[0]))
            selected = next((case for case in body["cases"] if case["id"] == case_id), None)
            if selected is None:
                return {"state": "stale"}
            current = {"product": product, "draft": draft, "revision": revision,
                       "receipt": receipt, "title": body["title"], "case": selected}
            if not previous:
                return {"state": "saved_case", "record": current}
            # save() appends active-head + 1 in one transaction. Read exactly
            # that previous commit, never a matching record from further back.
            older = db.execute(
                """SELECT body, receipt FROM draft_revisions WHERE product=? AND draft=? AND revision=?
                   AND length(CAST(body AS BLOB)) <= 262144""",
                (product, draft, revision - 1),
            ).fetchone() if revision > 1 else None
            if older is None:
                return {"state": "no_previous_saved_case", "current": current}
            _id(older[1])
            earlier = _validated_body(json.loads(older[0]))
            earlier_case = next((case for case in earlier["cases"] if case["id"] == case_id), None)
            if earlier_case is None:
                return {"state": "no_previous_saved_case", "current": current}
            return {"state": "previous_saved_case", "current": current,
                    "previous": {"revision": revision - 1, "title": earlier["title"], "case": earlier_case}}
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return {"state": "unavailable"}


def _latest_saved(path, value):
    if value.keys() != {"product", "draft", "mode"} or value["mode"] != "latest_saved":
        return {"state": "invalid"}
    try:
        product, draft = (_id(value[key]) for key in ("product", "draft"))
    except ValueError:
        return {"state": "invalid"}
    try:
        with closing(_readonly(path)) as db:
            if db.execute("PRAGMA user_version").fetchone() != (1,):
                return {"state": "unavailable"}
            row = db.execute(
                """SELECT r.revision,r.receipt,r.body FROM draft_workspace w
                   JOIN draft_heads h ON h.product=w.product AND h.draft=w.draft
                   JOIN draft_revisions r ON r.product=h.product AND r.draft=h.draft AND r.revision=h.revision
                   WHERE w.slot=1 AND w.product=? AND w.draft=?""",
                (product, draft),
            ).fetchone()
            if row is None:
                return {"state": "unavailable"}
            revision, receipt, raw = row
            if type(revision) is not int or not 1 <= revision < 1 << 63:
                return {"state": "unavailable"}
            return {"state": "draft", "record": {"product": product, "draft": draft, "revision": revision,
                    "receipt": _id(receipt), "body": _validated_body(json.loads(raw))}}
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return {"state": "unavailable"}


def action(workspace, name, value):
    db_file = Path(workspace) / "drafts-v1.sqlite3"
    if db_file.is_symlink() or (db_file.exists() and not db_file.is_file()):
        return {"state": "unavailable"}
    if name == "read_draft" and value is not None:
        if isinstance(value, dict) and "mode" in value:
            if value["mode"] == "previous_saved_case":
                return _compare_saved_case(db_file, value, previous=True)
            return _latest_saved(db_file, value)
        return _compare_saved_case(db_file, value)
    try:
        with closing(DraftStore(db_file)) as db:
            live = db.initial()
            if name == "read_draft" and value is None:
                return {"state": "draft", "record": live}
            if (
                name != "save_draft" or not isinstance(value, dict)
                or value.keys() != {"revision", "body"}
            ):
                return {"state": "invalid"}
            receipt = db.save(live["product"], live["draft"], value["revision"], value["body"])
            return {"state": "saved", **receipt}
    except DraftConflict as exc:
        return {"state": "conflict", "revision": exc.revision}
    except (sqlite3.Error, OSError):
        return {"state": "unavailable"}
    except (TypeError, ValueError):
        return {"state": "invalid"}
