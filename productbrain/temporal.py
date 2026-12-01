"""Internal temporal semantics for supplied facts. No production query integration."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from itertools import combinations
import re
from types import MappingProxyType

from .attributes import REFERENCE_PATTERN, validate_applicability
from .relationships import compare_scopes, endpoint_compatibility, relationship_scope


class Boundary(Enum):
    UNKNOWN = "unknown"
    OPEN = "open"


UNKNOWN = Boundary.UNKNOWN
OPEN = Boundary.OPEN


def _point(value, precision):
    if precision == "day" and type(value) is date:
        return value
    if precision == "instant" and isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(timezone.utc)
    raise ValueError("Point does not match precision or timestamp has no UTC offset")


@dataclass(frozen=True)
class Interval:
    precision: str
    start: date | Boundary = UNKNOWN
    end: date | Boundary = UNKNOWN
    event: bool = False

    def __post_init__(self):
        if self.precision not in ("day", "instant"):
            raise ValueError("Unknown interval precision")
        for key in ("start", "end"):
            value = getattr(self, key)
            if not isinstance(value, Boundary):
                object.__setattr__(self, key, _point(value, self.precision))
        if self.event:
            if isinstance(self.start, Boundary) or self.end is not UNKNOWN:
                raise ValueError("Event requires one known point and no end")
        elif isinstance(self.start, date) and isinstance(self.end, date) and self.start >= self.end:
            raise ValueError("Empty or reversed interval")

    def at(self, point):
        """Return yes, no or unknown for point membership."""
        point = _point(point, self.precision)
        if self.event:
            return "yes" if point == self.start else "no"
        if ((isinstance(self.start, date) and point < self.start)
                or (isinstance(self.end, date) and point >= self.end)):
            return "no"
        return "unknown" if UNKNOWN in (self.start, self.end) else "yes"


def interval_overlap(left, right):
    if left.precision != right.precision:
        return "incomparable"
    if left.event:
        return right.at(left.start)
    if right.event:
        return left.at(right.start)
    if any(isinstance(a.end, date) and isinstance(b.start, date) and a.end <= b.start
           for a, b in ((left, right), (right, left))):
        return "no"
    if UNKNOWN in (left.start, left.end, right.start, right.end):
        return "unknown"
    return "yes"


def interval_contains(outer, inner):
    if outer.precision != inner.precision:
        return "incomparable"
    if inner.event:
        return outer.at(inner.start)
    if outer.event or interval_overlap(outer, inner) == "no":
        return "no"
    unresolved = False
    for a, b, lower in ((outer.start, inner.start, True), (outer.end, inner.end, False)):
        if a is OPEN:
            continue
        if UNKNOWN in (a, b):
            unresolved = True
        elif b is OPEN or (a > b if lower else a < b):
            return "no"
    return "unknown" if unresolved else "yes"


def recorded_by(recorded_at, cutoff):
    """Inclusive UTC instant or UTC calendar-day cutoff, never source time."""
    if recorded_at is None:
        return "unknown"
    recorded_at = _point(recorded_at, "instant")
    if type(cutoff) is date:
        return "yes" if recorded_at.date() <= cutoff else "no"
    return "yes" if recorded_at <= _point(cutoff, "instant") else "no"


# Describes supplied lifecycle values only. Review and evidence are independent.
LIFECYCLES = MappingProxyType({
    "decision": ("proposed", "accepted", "rejected", "deferred", "withdrawn"),
    "assumption": ("recorded", "investigating", "retired"),
    "hypothesis": ("proposed", "testing", "concluded", "withdrawn"),
    "experiment": ("planned", "running", "completed", "cancelled"),
    "objective": ("proposed", "active", "achieved", "abandoned", "replaced"),
    "opportunity": ("identified", "investigating", "pursuing", "deferred", "closed"),
    "requirement": ("proposed", "accepted", "implemented", "replaced", "withdrawn"),
    "risk": ("identified", "monitoring", "mitigated", "closed"),
    "source_document": ("recorded", "revised", "withdrawn"),
})


def validate_lifecycle(entity_type, state):
    if state is not None and state not in LIFECYCLES.get(entity_type, ()):
        raise ValueError("Lifecycle state is not defined for this knowledge type")


@dataclass(frozen=True)
class View:
    product: str
    effective_at: date
    recorded_cutoff: date
    scope: dict | None
    accepted_only: bool = False

    def __post_init__(self):
        if not isinstance(self.product, str) or not self.product.strip():
            raise ValueError("A historical view needs an explicit product")
        for value in (self.effective_at, self.recorded_cutoff):
            _point(value, "day" if type(value) is date else "instant")
        validate_applicability(self.scope)


@dataclass(frozen=True)
class Revision:
    product: str
    identity: str
    revision: str
    effective: Interval
    recorded_at: datetime | None
    scope: dict | None
    review: str
    entity_type: str
    previous: str | None = None


def historical_eligibility(record, view, *, domains=None):
    """Assess a record without treating rejection/supersession as loss of history."""
    if record.product != view.product or (view.accepted_only and record.review != "accepted"):
        return "ineligible"
    known = recorded_by(record.recorded_at, view.recorded_cutoff)
    applies = record.effective.at(view.effective_at)
    scope = compare_scopes(record.scope, view.scope, domains=domains)
    if known == "no" or applies == "no" or scope.status == "disjoint":
        return "ineligible"
    if known == applies == "yes" and scope.status not in ("unknown", "incomparable"):
        return "eligible"
    return "unknown"


def select_revision(revisions, view, *, domains=None):
    """Choose only an eligible revision with explicit precedence over its peers."""
    by_id = {item.revision: item for item in revisions}
    if len(by_id) != len(revisions) or len({(r.product, r.identity) for r in revisions}) > 1:
        raise ValueError("Expected distinct revisions of one identity")
    known = {key: item for key, item in by_id.items()
             if recorded_by(item.recorded_at, view.recorded_cutoff) == "yes"}
    ancestry = {}
    for key in known:
        seen = {key}
        previous = known[key].previous
        while previous in known:
            if previous in seen:
                raise ValueError("Revision lineage contains a cycle")
            seen.add(previous)
            previous = known[previous].previous
        ancestry[key] = seen - {key}
    assessments = {key: historical_eligibility(item, view, domains=domains)
                   for key, item in by_id.items()}
    eligible = {key for key, status in assessments.items() if status == "eligible"}
    uncertain = {key for key, status in assessments.items() if status == "unknown"}
    heads = eligible - set().union(*(ancestry[key] for key in eligible))
    if len(heads) > 1:
        return "ambiguous", None
    if heads:
        head = next(iter(heads))
        if not uncertain - ancestry[head]:
            return "eligible", by_id[head]
    return ("unknown" if uncertain else "ineligible"), None


@dataclass(frozen=True)
class Replacement:
    newer: Revision
    older: Revision
    effective: Interval
    recorded_at: datetime | None
    scope: dict | None
    evidence: tuple[str, ...]
    review: str
    epistemic: str
    predicate: str = "SUPERSEDES"
    withdrawn_at: datetime | None = None


def _replacement_scope(edge, domains):
    return relationship_scope("SUPERSEDES", edge.newer.scope, edge.scope, edge.older.scope, domains=domains)


def _as_scope(result):
    if result.status == "universal":
        return {"state": "universal"}
    return {
        "state": "restricted",
        **{key: axes for key, index in (("include", 1), ("exclude", 2))
           if (axes := {row[0]: list(row[index]) for row in result.conditions if row[index]})},
    }


def _qualified(edge, view):
    return (edge.predicate == "SUPERSEDES"
            and edge.newer.identity != edge.older.identity
            and edge.newer.product == edge.older.product == view.product
            and endpoint_compatibility("SUPERSEDES", edge.newer.entity_type,
                                       edge.older.entity_type).classification == "preferred"
            and edge.newer.review == edge.older.review == edge.review == "accepted"
            and edge.epistemic == "source_explicit" and bool(edge.evidence)
            and all(isinstance(ref, str) and re.fullmatch(REFERENCE_PATTERN, ref)
                    for ref in edge.evidence))


def replacement_at(edge, view, *, domains=None):
    """Assess an explicit decision replacement at two supplied cutoffs."""
    if not _qualified(edge, view):
        return "unknown"
    recorded = [recorded_by(item.recorded_at, view.recorded_cutoff)
                for item in (edge, edge.newer, edge.older)]
    if "no" in recorded:
        return "not_yet_recorded"
    if "unknown" in recorded:
        return "unknown"
    point = _point(view.effective_at, edge.effective.precision)
    if isinstance(edge.effective.start, date) and point < edge.effective.start:
        return "not_yet_effective"
    shared = _replacement_scope(edge, domains)
    if shared.status == "disjoint":
        return "unaffected"
    if shared.status not in ("universal", "restricted"):
        return "unknown"
    coverage = compare_scopes(view.scope, _as_scope(shared), domains=domains)
    if coverage.status == "disjoint":
        return "unaffected"
    if coverage.status in ("unknown", "incomparable"):
        return "unknown"
    # Expiry or a known withdrawal requires a separate reinstatement assertion.
    if edge.withdrawn_at is not None and recorded_by(edge.withdrawn_at, view.recorded_cutoff) == "yes":
        return "unknown"
    if edge.effective.at(point) != "yes" or edge.newer.effective.at(point) != "yes":
        return "unknown"
    if edge.older.effective.at(point) != "yes":
        return "unknown"
    if coverage.status == "equivalent" or coverage.containment == "left_in_right":
        return "fully_replaced"
    return "partially_replaced"


def replacements_at(edges, view, *, domains=None):
    """Preserve disjoint outcomes and flag competition without using recency."""
    results = tuple(replacement_at(edge, view, domains=domains) for edge in edges)
    active = [edge for edge, result in zip(edges, results, strict=True)
              if result in ("fully_replaced", "partially_replaced")]
    for a, b in combinations(active, 2):
        if a.older.identity != b.older.identity or a.newer.identity == b.newer.identity:
            continue
        shared = relationship_scope("SUPERSEDES", _as_scope(_replacement_scope(a, domains)),
                                    view.scope, _as_scope(_replacement_scope(b, domains)), domains=domains)
        if shared.status in ("universal", "restricted"):
            return "ambiguous", results
        if shared.status != "disjoint":
            return "unknown", results
    return ("unknown" if "unknown" in results else "resolved"), results


def supplied_cycle(edges, view, *, compatible_interpretation=None, domains=None):
    """Classify one ordered closed chain, never discover cycles in stored graphs."""
    if len(edges) < 2 or any(edge.predicate != "SUPERSEDES" for edge in edges):
        raise ValueError("A cycle requires at least two supersession assertions")
    if any(a.older.identity != b.newer.identity for a, b in zip(edges, (*edges[1:], edges[0]), strict=True)):
        raise ValueError("Supplied supersession assertions do not form a directed cycle")
    if any(a.older.revision != b.newer.revision for a, b in zip(edges, (*edges[1:], edges[0]), strict=True)):
        return "unresolved"
    if any(not _qualified(edge, view) for edge in edges):
        return "unresolved"
    if any(recorded_by(item.recorded_at, view.recorded_cutoff) != "yes"
           for edge in edges for item in (edge, edge.newer, edge.older)):
        return "unresolved"
    temporal = [interval_overlap(a.effective, b.effective) for a, b in combinations(edges, 2)]
    if "no" in temporal:
        return "separate_periods"
    if "incomparable" in temporal:
        return "incomparable"
    outcomes = [replacement_at(edge, view, domains=domains) for edge in edges]
    if any(status in ("not_yet_recorded", "not_yet_effective") for status in outcomes):
        return "unresolved"
    shared_scope = view.scope
    for edge in edges:
        shared = relationship_scope("SUPERSEDES", shared_scope, edge.scope, edge.newer.scope, domains=domains)
        if shared.status == "disjoint":
            return "separate_scopes"
        if shared.status not in ("universal", "restricted"):
            return "incomparable" if shared.status == "incomparable" else "unresolved"
        common = relationship_scope("SUPERSEDES", _as_scope(shared), edge.older.scope,
                                    {"state": "universal"}, domains=domains)
        if common.status == "disjoint":
            return "separate_scopes"
        if common.status not in ("universal", "restricted"):
            return "incomparable" if common.status == "incomparable" else "unresolved"
        shared_scope = _as_scope(common)
    if "unknown" in outcomes or "unknown" in temporal:
        return "unresolved"
    if compatible_interpretation is True:
        return "compatible_interpretation"
    return "inconsistent" if compatible_interpretation is False else "potentially_inconsistent"
