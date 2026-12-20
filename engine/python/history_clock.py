"""Immutable bitemporal assertions. Source dates never set the recorded clock."""
from dataclasses import dataclass
from datetime import datetime, timezone


def instant(value):
    """Fixed-width canonical second precision UTC for deterministic SQLite ordering."""
    if not isinstance(value, str) or len(value) != 20 or not value.endswith("Z"):
        raise ValueError("An explicit UTC instant is required.")
    dt = datetime.fromisoformat(value[:-1] + "+00:00")
    if dt.isoformat(timespec="seconds").replace("+00:00", "Z") != value:
        raise ValueError("An explicit canonical UTC instant is required.")
    return value


def key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 120 or "\x00" in value:
        raise ValueError("An exact key is required.")
    return value


@dataclass(frozen=True)
class Assertion:
    product: str
    feature: str
    revision: str
    cohort: str
    citation: str
    start: str | None
    end: str | None
    end_kind: str
    document_at: str | None = None
    receiver: str | None = None
    received_at: str | None = None
    supersedes: str | None = None

    def __post_init__(self):
        for value in (self.product, self.feature, self.revision, self.cohort, self.citation):
            key(value)
        for stamp in (self.start, self.end, self.document_at, self.received_at):
            if stamp is not None:
                instant(stamp)
        if (self.end_kind not in ("fixed", "open", "unknown")
                or (self.end_kind == "fixed") != (self.end is not None)
                or self.end is not None and self.start is not None and self.end <= self.start
                or (self.receiver is None) != (self.received_at is None)):
            raise ValueError("Inconsistent temporal bounds or receipt.")
        if self.receiver is not None:
            key(self.receiver)
        if self.supersedes is not None:
            key(self.supersedes)


_COLUMNS = ("product", "feature", "revision", "cohort", "citation", "start", "end", "end_kind",
            "document_at", "receiver", "received_at", "supersedes", "recorded_at")
_SCHEMA = """CREATE TABLE IF NOT EXISTS historical_assertions (
    product TEXT NOT NULL, feature TEXT NOT NULL, revision TEXT NOT NULL,
    cohort TEXT NOT NULL, citation TEXT NOT NULL, start TEXT, end TEXT,
    end_kind TEXT NOT NULL CHECK (end_kind IN ('fixed','open','unknown')),
    document_at TEXT, receiver TEXT, received_at TEXT, supersedes TEXT, recorded_at TEXT NOT NULL,
    PRIMARY KEY (product, feature, revision)
)"""


def _authorization(revisions):
    if revisions is None:
        return "", {}
    if not isinstance(revisions, (tuple, list, frozenset, set)) or len(revisions) > 250:
        raise ValueError("Use a bounded exact-revision authorization set.")
    ordered = sorted({key(revision) for revision in revisions})
    bindings = {f"allowed_{index}":revision for index, revision in enumerate(ordered)}
    if not bindings:
        return " AND 0", {}
    return " AND revision IN (" + ",".join(":" + name for name in bindings) + ")", bindings


class History:
    def __init__(self, db, *, clock=None):
        self.db = db
        self.clock = clock or (lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        db.execute(_SCHEMA)
        db.execute("""CREATE INDEX IF NOT EXISTS history_scope_recorded
                      ON historical_assertions(product,feature,cohort,recorded_at,revision)""")

    def append(self, assertion):
        # Caller holds the workspace write transaction. Recorded time comes
        # from the process clock, never a supplied document or receipt field.
        if not self.db.in_transaction:
            raise RuntimeError("A workspace write transaction is required.")
        recorded = instant(self.clock())
        if assertion.supersedes is not None:
            target = self.exact(assertion.product, assertion.feature, assertion.supersedes)
            if (target is None or target["cohort"] not in ("all", assertion.cohort)
                    or target["recorded_at"] > recorded):
                raise ValueError("The superseded revision is unavailable within this scope.")
        self.db.execute("INSERT INTO historical_assertions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (*(getattr(assertion,k) for k in _COLUMNS[:-1]), recorded))
        return recorded

    def exact(self, product, feature, revision):
        row = self.db.execute("""SELECT * FROM historical_assertions
                                 WHERE product=? AND feature=? AND revision=?""",
                              tuple(map(key, (product, feature, revision)))).fetchone()
        return None if row is None else dict(zip(_COLUMNS, row, strict=True))

    def scoped_events(self, product, feature, cohort, *, known, after=None, corrections_only=False, limit=40, allowed_revisions=None):
        """Bounded read-only record rail; not a selector for policy applicability."""
        product, feature, cohort = map(key, (product, feature, cohort))
        known = instant(known)
        if after is not None:
            after = instant(after)
        if (type(corrections_only) is not bool or type(limit) is not int or not 1 <= limit <= 100
                or after is not None and after > known):
            raise ValueError("Expected a bounded recorded event rail.")
        authority, bindings = _authorization(allowed_revisions)
        rows = self.db.execute(
            f"""SELECT * FROM historical_assertions
               WHERE product=:product AND feature=:feature AND cohort IN ('all',:cohort)
                 AND recorded_at<=:known AND (:after IS NULL OR recorded_at>:after)
                 AND (:corrections=0 OR supersedes IS NOT NULL) {authority}
               ORDER BY recorded_at DESC,revision DESC LIMIT :cap""",
            {"product":product,"feature":feature,"cohort":cohort,"known":known,"after":after,
             "corrections":int(corrections_only),"cap":limit+1, **bindings},
        ).fetchall()
        return {"events":[dict(zip(_COLUMNS,data,strict=True)) for data in rows[:limit]],"truncated":len(rows)>limit}

    def view(self, product, feature, cohort, *, at, known, limit=40, enabled=True, allowed_revisions=None):
        if type(enabled) is not bool or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("A bounded snapshot is required.")
        product, feature, cohort = map(key, (product, feature, cohort))
        if not enabled:
            return {"state":"historical_selector_off", "applicable":[], "unknown":[], "truncated":False}
        at, known = instant(at), instant(known)
        # One statement: recorded cutoff and effective eligibility precede
        # supersession and pagination. Unknown bounds cannot suppress a row.
        authority, bindings = _authorization(allowed_revisions)
        rows = self.db.execute(
            f"""WITH scoped AS (
                 SELECT *, CASE
                   WHEN start IS NOT NULL AND start > :at THEN 'outside'
                   WHEN end_kind='fixed' AND end <= :at THEN 'outside'
                   WHEN start IS NULL OR end_kind='unknown' THEN 'unknown'
                   ELSE 'applicable' END AS applicability
                 FROM historical_assertions
                 WHERE product=:product AND feature=:feature AND cohort IN ('all',:cohort)
                   AND recorded_at<=:known {authority}
               ) SELECT s.* FROM scoped s
               WHERE s.applicability!='outside'
                 AND NOT EXISTS (
                   SELECT 1 FROM scoped n WHERE n.applicability='applicable' AND n.supersedes=s.revision
                 )
               ORDER BY s.recorded_at,s.revision LIMIT :cap""",
            {"product":product, "feature":feature, "cohort":cohort, "at":at, "known":known, "cap":limit+1, **bindings},
        ).fetchall()
        fields = (*_COLUMNS, "applicability")
        result = {"state":"snapshot", "applicable":[], "unknown":[], "truncated":len(rows)>limit}
        for row in rows[:limit]:
            result[row[-1]].append(dict(zip(fields, row, strict=True)))
        return result
