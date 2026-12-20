"""Disposable PRB-008 draft repository; the workspace owner is its only caller.

The store journals draft text, not approved policy. Identifiers are opaque,
titles are presentation, and only a committed transaction earns a receipt.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import uuid

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS draft_workspace (
      slot INTEGER PRIMARY KEY CHECK (slot=1),
      product TEXT NOT NULL, draft TEXT NOT NULL, seed_case TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS draft_heads (
      product TEXT NOT NULL, draft TEXT NOT NULL, revision INTEGER NOT NULL,
      PRIMARY KEY (product, draft)
    )""",
    """CREATE TABLE IF NOT EXISTS draft_revisions (
      product TEXT NOT NULL, draft TEXT NOT NULL, revision INTEGER NOT NULL,
      body TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE,
      PRIMARY KEY (product, draft, revision),
      FOREIGN KEY (product, draft) REFERENCES draft_heads(product, draft)
    )""",
)


class DraftConflict(ValueError):
    def __init__(self, revision):
        super().__init__("Another session saved a newer revision. Your edits are still a draft.")
        self.revision = revision


def _id(value):
    if not isinstance(value, str) or len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("A local record ID is invalid.")
    return value


def _text(value, limit=4096):
    if not isinstance(value, str) or "\x00" in value or len(value.encode("utf-8")) > limit:
        raise ValueError("Draft text is not supported.")
    return value


def _validated_body(payload):
    if not isinstance(payload, dict) or set(payload) != {"title", "active_case", "cases"}:
        raise ValueError("The draft has an invalid shape.")
    rows = payload["cases"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        raise ValueError("A draft needs between one and fifty cases.")
    cases = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "name", "condition", "outcome"}:
            raise ValueError("A case has an invalid shape.")
        outcome = None if row["outcome"] is None else _text(row["outcome"])
        cases.append({
            "id": _id(row["id"]), "name": _text(row["name"], 512),
            "condition": _text(row["condition"]), "outcome": outcome,
        })
    case_ids = {row["id"] for row in cases}
    active = _id(payload["active_case"])
    if len(case_ids) != len(cases) or active not in case_ids:
        raise ValueError("Each case needs a distinct ID and the active case must exist.")
    return {"title": _text(payload["title"], 512), "active_case": active, "cases": cases}


def _readonly(path):
    # Keep the authenticated /proc/self/fd path and SQLite's WAL visibility.
    # Do not resolve the descriptor path or mark a live database immutable.
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True,
                         timeout=2.0, isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def _write(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class DraftStore:
    def __init__(self, path):
        self._db = sqlite3.connect(Path(path), timeout=2.0, isolation_level=None)
        try:
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("PRAGMA trusted_schema=OFF")
            with _write(self._db):
                version = self._db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    has_tables = self._db.execute(
                        "SELECT 1 FROM sqlite_schema WHERE type='table' LIMIT 1"
                    ).fetchone()
                    if has_tables:
                        raise ValueError("An existing unversioned database was not opened as a workspace.")
                    for statement in SCHEMA:
                        self._db.execute(statement)
                    self._db.execute("PRAGMA user_version=1")
                elif version != 1:
                    raise ValueError("This workspace uses an unsupported schema.")
        except BaseException:
            self._db.close()
            raise

    def close(self):
        self._db.close()

    def initial(self):
        """Return one stable explicit local draft identity for this early UI."""
        with _write(self._db):
            row = self._db.execute(
                "SELECT product, draft, seed_case FROM draft_workspace WHERE slot=1"
            ).fetchone()
            if row is None:
                row = tuple(uuid.uuid4().hex for _ in range(3))
                self._db.execute("INSERT INTO draft_workspace VALUES (1,?,?,?)", row)
        product, draft, case = row
        return self.read(product, draft) or {
            "product": product, "draft": draft, "revision": 0, "receipt": None,
            "body": {"title": "", "active_case": case,
                     "cases": [{"id": case, "name": "", "condition": "", "outcome": None}]},
        }

    def save(self, product, draft, expected_revision, payload):
        product, draft = _id(product), _id(draft)
        if type(expected_revision) is not int or not 0 <= expected_revision < (1 << 63) - 1:
            raise ValueError("The expected revision is invalid.")
        text = json.dumps(_validated_body(payload), ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > 262144:
            raise ValueError("The draft exceeds its storage budget.")
        receipt = uuid.uuid4().hex
        with _write(self._db):
            row = self._db.execute(
                "SELECT revision FROM draft_heads WHERE product=? AND draft=?", (product, draft)
            ).fetchone()
            current = row[0] if row else 0
            if expected_revision != current:
                raise DraftConflict(current)
            new = current + 1
            if row:
                self._db.execute("UPDATE draft_heads SET revision=? WHERE product=? AND draft=?",
                                 (new, product, draft))
            else:
                self._db.execute("INSERT INTO draft_heads VALUES (?,?,?)", (product, draft, new))
            self._db.execute("INSERT INTO draft_revisions VALUES (?,?,?,?,?)",
                             (product, draft, new, text, receipt))
        return {"product": product, "draft": draft, "revision": new, "receipt": receipt}

    def read(self, product, draft, revision=None):
        product, draft = _id(product), _id(draft)
        if revision is not None and (type(revision) is not int or not 1 <= revision < 1 << 63):
            raise ValueError("The requested revision is invalid.")
        found = self._db.execute(
            """SELECT r.revision, r.body, r.receipt FROM draft_revisions r
            JOIN draft_heads h ON h.product=r.product AND h.draft=r.draft
            WHERE r.product=? AND r.draft=? AND r.revision=coalesce(?,h.revision)""",
            (product, draft, revision),
        ).fetchone()
        if found is None:
            return None
        return {"product": product, "draft": draft, "revision": found[0],
                "body": json.loads(found[1]), "receipt": found[2]}
