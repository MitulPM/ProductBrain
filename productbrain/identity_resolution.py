"""Bounded candidate resolution over a PB-013 read snapshot."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import NamedTuple

from . import entity_lookup, identity_storage, label_storage, proposal_v2, temporal
from .identity_labels import comparison_key
from .vocabulary import ENTITIES

ENTITY_TYPES = frozenset(entry.id for entry in ENTITIES)
MAX_HITS_PER_KIND = 64
LABEL_SQL = """
WITH hits AS MATERIALIZED (
    SELECT product_id, identity_id, revision_id, recorded_key FROM entity_revision_labels
    WHERE product_id=? AND comparison_key=? AND recorded_key<=?
    ORDER BY recorded_key,identity_id,revision_id LIMIT ?
)
SELECT h.identity_id,h.revision_id,json_extract(r.metadata,'$.name'),r.entity_type,
       NULL,NULL,NULL,NULL,NULL
FROM hits AS h CROSS JOIN knowledge_revisions AS r
WHERE r.product_id=h.product_id AND r.category='entity'
  AND r.identity_id=h.identity_id AND r.revision_id=h.revision_id
ORDER BY h.recorded_key,h.identity_id,h.revision_id
"""
ALIAS_SQL = """
WITH hits AS MATERIALIZED (
    SELECT product_id, alias_id, recorded_key FROM entity_alias_keys
    WHERE product_id=? AND comparison_key=? AND recorded_key<=?
    ORDER BY recorded_key,alias_id LIMIT ?
)
SELECT a.identity_id,a.alias_id,a.label,NULL,a.origin,a.evidence_id,
       a.effective_start,a.effective_end,a.effective_precision
FROM hits AS h CROSS JOIN entity_alias_assertions AS a
WHERE a.product_id=h.product_id AND a.alias_id=h.alias_id
ORDER BY h.recorded_key,h.alias_id
"""


@dataclass(frozen=True)
class Candidate:
    identity_id: str
    entity_type: str | None
    label: str | None
    matched_label: str
    match_basis: str
    revision_id: str | None = None
    alias_id: str | None = None
    origin: str | None = None
    evidence_id: str | None = None
    temporal_status: str = "unspecified"
    alias_effective_status: str | None = None


class Resolution(NamedTuple):
    status: str
    candidates: tuple = ()
    limits: tuple = ()


def _cutoff(value):
    if type(value) is date:
        value = datetime.combine(value, time.max, timezone.utc)
    if value is not None and not isinstance(value, datetime):
        raise ValueError("Recorded cutoff must be a date or a timezone-aware datetime")
    return label_storage.recorded_key(value if value is not None
                                      else datetime.max.replace(tzinfo=timezone.utc))


def _interval(start, end, precision, point):
    if precision is None or (precision == "day") != (type(point) is date):
        return "unknown"
    return proposal_v2._effective({"start": start or "unknown", "end": end or "unknown",
                                  "precision": precision}).at(point)


def _label_lineage(reader, identity, revision, cutoff):
    named = None
    lineage = set()
    for _ in range(entity_lookup.MAX_SELECTION_REVISIONS):
        if revision is None or _cutoff(datetime.fromisoformat(revision.recorded_at)) > cutoff:
            break
        lineage.add(revision.revision_id)
        if named is None and revision.name is not None:
            named = revision
        if not revision.previous_revision_id or revision.previous_revision_id in lineage:
            break
        revision = reader.revision(identity, revision.previous_revision_id)
    return named, lineage


def resolve(reader, *, label=None, identity_id=None, entity_type=None, view=None,
            recorded_cutoff=None, limit=10):
    """Find candidates without resolving equivalence or mutating knowledge."""
    if (label is None) == (identity_id is None) or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Supply exactly one lookup term and a candidate limit of 1–50")
    if entity_type is not None and (not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES):
        raise ValueError("Unknown entity type restriction")
    if view is not None and (view.product != reader.product_id or recorded_cutoff is not None):
        raise entity_lookup.LookupUnavailable("invalid_product_scope")
    if identity_id is not None:
        if entity_type is not None or view is not None or recorded_cutoff is not None:
            raise ValueError("Use an exact revision or historical view for contextual identity information")
        identity = reader.identity(identity_id)
        return Resolution("exact_identity", (identity,)) if identity else Resolution("no_candidate")
    key = comparison_key(label)
    db = reader._db
    if not label_storage.installed(db):
        raise entity_lookup.LookupUnavailable("label_index_requires_migration")
    cutoff = _cutoff(view.recorded_cutoff if view is not None else recorded_cutoff)
    args = (reader.product_id, key, cutoff, MAX_HITS_PER_KIND + 1)
    names = db.execute(LABEL_SQL, args).fetchall()
    aliases = db.execute(ALIAS_SQL, args).fetchall()
    limits = set()
    if max(len(names), len(aliases)) > MAX_HITS_PER_KIND:
        limits.add("candidate_rows")
    if aliases and identity_storage.installed(db):
        aliases = [row for row in aliases[:MAX_HITS_PER_KIND] if not db.execute("""
            SELECT 1 FROM identity_review_actions AS reversal
            JOIN entity_alias_assertions AS a
              ON a.product_id=reversal.product_id AND a.reviewed_action_id=reversal.reverses
            WHERE a.product_id=? AND a.alias_id=? AND reversal.recorded_key<=?
        """, (reader.product_id, row[1], cutoff)).fetchone()]
    candidates = {}
    authority = {}
    order = {"current_label": 0, "explicit_alias": 1, "historical_label": 2, "recorded_label": 3}
    for identity, item, matched, kind, origin, evidence, start, end, precision in (
            names[:MAX_HITS_PER_KIND] + aliases[:MAX_HITS_PER_KIND]):
        # Alias effective context is independent of the label revision.
        alias_effective = (_interval(start, end, precision, view.effective_at)
                           if origin and view is not None else None)
        if alias_effective == "no":
            continue
        if identity not in authority:
            selected = reader.current(identity, view) if view is not None else None
            current, lineage = (_label_lineage(reader, identity, selected.revision, cutoff)
                                if selected is not None and selected.revision is not None else (None, ()))
            authority[identity] = selected, current, lineage
        selected, current, lineage = authority[identity]
        status = selected.status if selected is not None else "unspecified"
        if status == "revision_limit":
            limits.add("revisions")
        if origin:
            basis = "explicit_alias"
            if current is not None:
                kind = current.entity_type
            else:
                # No guessed type or most-recent revision. Resolve a stable type
                # only if all recorded rows fit in the revision budget.
                rows = db.execute(entity_lookup.HISTORY_SQL, (
                    reader.product_id, identity, "", entity_lookup.MAX_SELECTION_REVISIONS + 1)).fetchall()
                if len(rows) > entity_lookup.MAX_SELECTION_REVISIONS:
                    limits.add("revisions")
                else:
                    types = {row[3] for row in rows if _cutoff(datetime.fromisoformat(row[4])) <= cutoff}
                    kind = next(iter(types)) if len(types) == 1 else None
        else:
            basis = ("current_label" if current is not None and current.revision_id == item else
                     "historical_label" if item in lineage else "recorded_label")
        if entity_type is not None and kind != entity_type:
            if origin and kind is None:
                limits.add("unresolved_type")
            continue
        display = current.name if current is not None else (None if origin else matched)
        value = Candidate(identity, kind, display, matched, basis,
                          revision_id=None if origin else item, alias_id=item if origin else None,
                          origin=origin, evidence_id=evidence, temporal_status=status,
                          alias_effective_status=alias_effective)
        rank = (order[basis], matched != label, item)
        if identity not in candidates or rank < candidates[identity][0]:
            candidates[identity] = rank, value
    ordered = sorted(candidates.values(), key=lambda pair: (pair[0][:2], pair[1].identity_id))
    if len(ordered) > limit:
        limits.add("returned_identities")
    visible = tuple(value for _, value in ordered[:limit])
    if limits:
        return Resolution("incomplete", visible, tuple(sorted(limits)))
    if not visible:
        return Resolution("no_candidate")
    if len(visible) > 1:
        return Resolution("multiple_candidates", visible)
    if (visible[0].temporal_status in ("ambiguous", "unknown")
            or visible[0].alias_effective_status == "unknown"):
        return Resolution("temporal_ambiguity", visible)
    kind = "alias" if visible[0].match_basis == "explicit_alias" else "label"
    return Resolution(f"unique_{kind}_candidate", visible)
