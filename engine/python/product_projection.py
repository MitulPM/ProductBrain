"""Read-only overview of existing product knowledge. No writes or promotion.

Inputs come from already-authorized repository readers, never raw client
requests. Types and explicit evidence decide presentation independently.
"""
from dataclasses import dataclass

DIMENSIONS = {
    "identity": ("product", "strategy"),
    "customer": ("persona", "segment", "user_segment", "journey", "need", "pain_point", "problem", "opportunity"),
    "behavior": ("feature", "workflow", "requirement"),
    "intent": ("objective", "initiative", "strategy", "requirement"),
    "reasoning": ("decision", "assumption", "hypothesis", "risk"),
    "evidence": ("source_document", "evidence", "observation", "experiment"),
    "execution": ("release", "feature", "workflow", "team"),
    "performance": ("metric", "outcome", "experiment"),
}
PERSPECTIVES = ("observed", "intended", "implemented", "verified", "measured")
CANONICAL = frozenset(x for types in DIMENSIONS.values() for x in types)


@dataclass(frozen=True)
class View:
    """A scoped repository assertion with proof validated upstream.

    origin is the opaque reference to the exact source, confirmation receipt,
    build, check, or measurement that is eligible for this perspective.
    """
    origin: str
    summary: str
    state: str = "present"

    def __post_init__(self):
        if (not isinstance(self.origin, str) or not self.origin
                or not isinstance(self.summary, str) or not self.summary
                or self.state not in ("present", "conflicting", "stale", "inapplicable")):
            raise ValueError("Expected an exact reference and an explicit perspective state.")


@dataclass(frozen=True)
class ScopedRecord:
    product: str
    identity: str
    revision: str
    kind: str
    label: str
    observations: tuple[View, ...] = ()
    approved_intent: tuple[View, ...] = ()
    implementation: tuple[View, ...] = ()
    checks: tuple[View, ...] = ()
    measurement: tuple[View, ...] = ()


def _perspective(proofs):
    entries = [{"ref": p.origin, "text": p.summary, "state":p.state} for p in proofs]
    if not entries:
        return {"state": "missing", "evidence": []}
    # Multiple distinct pieces do not by themselves imply a conflict, just
    # as a matching build or measurement does not establish intent.
    states = {p.state for p in proofs}
    result = "conflicting" if "conflicting" in states else (next(iter(states)) if len(states) == 1 else "mixed")
    return {"state": result, "evidence": entries}


def project(records, selected, revision, *, legacy_reader=None, mode="overview"):
    if not isinstance(selected, str) or not selected or not isinstance(revision, str) or not revision:
        raise ValueError("An opaque product identity and request revision are required.")
    if mode not in ("overview", "previous") or (mode == "previous" and legacy_reader is None):
        raise ValueError("This projection reader is unavailable.")
    # Reject other scopes before reading labels or counting records. Production
    # still requires a product-filtered, authorized query at the repository.
    scoped = tuple(record for record in records if record.product == selected)
    if mode == "previous":
        return legacy_reader(selected, revision, scoped)
    groups = {name: [] for name in DIMENSIONS}
    for item in scoped:
        if item.kind not in CANONICAL:
            continue
        perspectives = dict(zip(PERSPECTIVES, map(_perspective, (
            item.observations, item.approved_intent, item.implementation, item.checks, item.measurement,
        )), strict=True))
        row = {"id":item.identity, "revision":item.revision, "type":item.kind, "label":item.label,
               "perspectives":perspectives}
        for dimension, allowed in DIMENSIONS.items():
            if item.kind in allowed:
                groups[dimension].append(row)
    return {"product":selected, "request":revision, "dimensions":groups}
