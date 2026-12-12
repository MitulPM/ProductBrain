"""Internal, snapshot-bound access by canonical entity key."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from . import migrations, projection, proposal_v2, temporal

MAX_PAGE = 50
MAX_SELECTION_REVISIONS = 64

IDENTITY_SQL = """
SELECT product_id, identity_id FROM knowledge_identities
WHERE product_id=? AND category='entity' AND identity_id=?
"""
_REVISION_COLUMNS = """
SELECT revision_id, previous_revision_id, legacy_version_id, entity_type, recorded_at,
       effective_at, effective_end, effective_precision, attributes, applicability,
       json_extract(metadata, '$.name'), json_extract(metadata, '$.effective.event')
FROM knowledge_revisions
WHERE product_id=? AND category='entity' AND identity_id=?
"""
REVISION_SQL = _REVISION_COLUMNS + " AND revision_id=?"
HISTORY_SQL = _REVISION_COLUMNS + " AND revision_id>? ORDER BY revision_id LIMIT ?"
EVIDENCE_SQL = """
SELECT e.evidence_id, v.source_id, p.version_id, p.span_id, p.start_line, p.end_line,
       v.content_sha256
FROM knowledge_revision_evidence AS e
JOIN knowledge_passages AS p ON p.product_id=e.product_id AND p.evidence_id=e.evidence_id
JOIN knowledge_source_versions AS v ON v.product_id=p.product_id AND v.version_id=p.version_id
WHERE e.product_id=? AND e.category='entity' AND e.identity_id=? AND e.revision_id=?
  AND e.evidence_id>?
ORDER BY e.evidence_id LIMIT ?
"""


class LookupUnavailable(ValueError):
    """Lookup cannot establish the requested read context."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class Identity(NamedTuple):
    product_id: str
    identity_id: str


class EvidencePointer(NamedTuple):
    evidence_id: str
    source_id: str
    version_id: str
    span_id: str
    start_line: int | None
    end_line: int | None
    content_sha256: str | None


@dataclass(frozen=True)
class Revision:
    identity: Identity
    revision_id: str
    previous_revision_id: str | None
    legacy_version_id: str | None
    entity_type: str | None
    recorded_at: str
    effective_start: str | None
    effective_end: str | None
    effective_precision: str | None
    effective_event: bool
    attributes: dict | None
    applicability: dict | None
    name: str | None


class Page(NamedTuple):
    records: tuple
    next_cursor: str | None


class Selection(NamedTuple):
    status: str
    revision: Revision | None = None


def _key(value, *, allow_empty=False):
    if (not isinstance(value, str) or len(value) > 256 or "\0" in value
            or (not value.strip() and not (allow_empty and value == ""))):
        raise ValueError("Invalid lookup key")
    return value


def _page(rows, limit, convert):
    visible = tuple(convert(row) for row in rows[:limit])
    return Page(visible, rows[limit - 1][0] if len(rows) > limit else None)


@contextmanager
def snapshot(path, product_id):
    """Open a read-only snapshot. Empty product denotes explicitly unclassified data."""
    try:
        _key(product_id, allow_empty=True)
    except ValueError as error:
        raise LookupUnavailable("invalid_product_scope") from error
    with closing(migrations._open(path, "ro")) as db:
        db.execute("BEGIN")
        ledger = db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if ledger is None:
            raise LookupUnavailable("unsupported_schema")
        versions = tuple(row[0] for row in db.execute("SELECT version FROM schema_migrations ORDER BY version LIMIT 6"))
        if versions not in ((1, 2), (1, 2, 3), (1, 2, 3, 4), (1, 2, 3, 4, 5)):
            raise LookupUnavailable("unsupported_schema")
        tables = {row[0] for row in db.execute("""
            SELECT name FROM sqlite_schema WHERE type='table' AND name IN (
              'knowledge_projection','knowledge_products','knowledge_identities',
              'knowledge_revisions','knowledge_revision_evidence','knowledge_passages',
              'knowledge_source_versions')
        """)}
        if len(tables) != 7:
            raise LookupUnavailable("incomplete_projection")
        try:
            state = projection.state(db)
        except ValueError as error:
            raise LookupUnavailable("incomplete_projection") from error
        if state["status"] != "current":
            raise LookupUnavailable("stale_projection")
        if not db.execute("SELECT 1 FROM knowledge_products WHERE product_id=?", (product_id,)).fetchone():
            raise LookupUnavailable("invalid_product_scope")
        yield EntityReader(db, product_id, state["generation"])


class EntityReader:
    """Use within snapshot(); keyed reads never inspect sources or unrelated entities."""

    def __init__(self, db, product_id, generation):
        self._db, self.product_id, self.generation = db, product_id, generation

    def identity(self, identity_id):
        row = self._db.execute(IDENTITY_SQL, (self.product_id, _key(identity_id))).fetchone()
        return Identity(*row) if row else None

    def _revision(self, identity_id, row):
        revision, previous, legacy, kind, recorded, start, end, precision, attrs, scope, name, effective = row
        return Revision(Identity(self.product_id, identity_id), revision, previous, legacy, kind,
                        recorded, start, end, precision, bool(effective),
                        json.loads(attrs) if attrs is not None else None,
                        json.loads(scope) if scope is not None else None, name)

    def revision(self, identity_id, revision_id):
        row = self._db.execute(REVISION_SQL, (self.product_id, _key(identity_id), _key(revision_id))).fetchone()
        return self._revision(identity_id, row) if row else None

    @staticmethod
    def _page_args(limit, after):
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise ValueError(f"Expected a page size of 1–{MAX_PAGE}")
        return _key(after, allow_empty=True), limit + 1

    def history(self, identity_id, *, limit=20, after=""):
        args = (self.product_id, _key(identity_id), *self._page_args(limit, after))
        rows = self._db.execute(HISTORY_SQL, args).fetchall()
        return _page(rows, limit, lambda row: self._revision(identity_id, row))

    def evidence(self, identity_id, revision_id, *, limit=20, after=""):
        args = (self.product_id, _key(identity_id), _key(revision_id), *self._page_args(limit, after))
        rows = self._db.execute(EVIDENCE_SQL, args).fetchall()
        return _page(rows, limit, lambda row: EvidencePointer(*row))

    def current(self, identity_id, view, *, domains=None):
        """Select only when established time, scope and lineage identify one eligible head."""
        if view.product != self.product_id:
            raise LookupUnavailable("invalid_product_scope")
        if self.identity(identity_id) is None:
            return Selection("not_found")
        rows = self._db.execute(HISTORY_SQL, (self.product_id, identity_id, "",
                                              MAX_SELECTION_REVISIONS + 1)).fetchall()
        if not rows:
            raise LookupUnavailable("incomplete_projection")
        if len(rows) > MAX_SELECTION_REVISIONS:
            return Selection("revision_limit")
        revisions = [self._revision(identity_id, row) for row in rows]
        by_id = {row.revision_id: row for row in revisions}
        precision = "day" if not isinstance(view.effective_at, datetime) else "instant"
        candidates = []
        for row in revisions:
            effective = temporal.Interval(precision)
            if row.effective_precision == precision:
                effective = proposal_v2._effective({
                    "precision": precision, "start": row.effective_start or "unknown",
                    "end": row.effective_end or "unknown", "event": row.effective_event,
                })
            candidates.append(temporal.Revision(
                self.product_id, identity_id, row.revision_id, effective,
                datetime.fromisoformat(row.recorded_at), row.applicability,
                "accepted" if row.legacy_version_id is None else "source_asserted",
                row.entity_type, row.previous_revision_id,
            ))
        status, chosen = temporal.select_revision(candidates, view, domains=domains)
        return Selection(status, by_id[chosen.revision] if chosen else None)
