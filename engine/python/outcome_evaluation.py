"""Read-only, assertion-by-assertion verification over admitted implementation evidence."""

from dataclasses import asdict, dataclass
import re

if __package__:
    from .implementation_evidence import Artifact, ObservationRecord, ObservationSnapshot, Target
else:
    from implementation_evidence import Artifact, ObservationRecord, ObservationSnapshot, Target

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z")
_BILLING = frozenset(("seat-record", "billing-record", "billing-event", "invoice-event", "ledger-record"))
_LIMIT = 128


def _key(value):
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _clock(value):
    return type(value) is int and 0 <= value < 2**53


def _value(value):
    return (type(value) is bool or type(value) is int and abs(value) < 2**53
            or type(value) is str and 1 <= len(value) <= 512 and bool(value.strip()) and "\x00" not in value)


@dataclass(frozen=True)
class ProofRule:
    kind: str
    method: str
    modality: str

    def __post_init__(self):
        if self.kind not in ("manual","machine_checked") or not all(map(_key,(self.method,self.modality))):
            raise ValueError("A positive independent proof rule is required.")


@dataclass(frozen=True)
class ExpectedAssertion:
    target: Target
    id: str
    expected: bool | int | str
    unit: str
    category: str
    max_age: int
    permitted: tuple[ProofRule, ...]

    def __post_init__(self):
        if (not isinstance(self.target,Target) or not _key(self.id) or not _value(self.expected) or not _key(self.unit)
                or self.category not in ("interaction","billing","other") or not _clock(self.max_age) or self.max_age == 0
                or not isinstance(self.permitted,tuple) or not 1 <= len(self.permitted) <= 12
                or not all(isinstance(rule,ProofRule) for rule in self.permitted)
                or len(set(self.permitted)) != len(self.permitted)
                or self.category == "billing" and any(rule.modality not in _BILLING for rule in self.permitted)):
            raise ValueError("A bounded expected value and applicable positive proof policy are required.")


@dataclass(frozen=True)
class Coverage:
    """Trusted reader attestations, not inferred from an empty or nonempty input."""
    target: Target
    available: bool
    complete: bool

    def __post_init__(self):
        if (not isinstance(self.target,Target) or type(self.available) is not bool or type(self.complete) is not bool
                or (self.complete and not self.available)):
            raise ValueError("A scoped coverage assessment is required.")

    @classmethod
    def from_snapshot(cls, snapshot):
        if not isinstance(snapshot,ObservationSnapshot):
            raise ValueError("An admitted evidence snapshot is required.")
        return cls(snapshot.target,snapshot.available,snapshot.complete)


def _qualifies(row, expected, *, built_at, now):
    return (
        isinstance(row,ObservationRecord) and row.target == expected.target and row.assertion == expected.id
        and type(row.value) is type(expected.expected) and _value(row.value) and row.unit == expected.unit
        and isinstance(row.source,Artifact) and all(map(_key,(row.origin,row.collector,row.method,row.modality)))
        and _clock(row.observed_at) and _clock(row.recorded_at) and built_at <= row.observed_at <= row.recorded_at <= now
        and any((row.kind,row.method,row.modality) == (rule.kind,rule.method,rule.modality) for rule in expected.permitted)
        and (row.kind != "machine_checked" or _key(row.producer) and row.collector != row.producer)
    )


def _proof(row):
    return {
        "value":row.value, "unit":row.unit, "observed_at":row.observed_at, "recorded_at":row.recorded_at,
        "kind":row.kind, "method":row.method, "modality":row.modality, "origin":row.origin,
        "source":asdict(row.source),
    }


def _deduplicate(rows):
    # Keep the earliest admitted provenance; repeated aliases cannot freshen a proof.
    # Distinct incompatible values are never deduplicated into a single conclusion.
    seen_origins, seen_artifacts, proofs = set(), set(), []
    ordered = sorted(rows, key=lambda row:(row.recorded_at,row.observed_at,row.origin,row.source.reference,
                                           row.source.digest,row.source.first or 0,row.source.last or 0,
                                           row.modality,row.method,row.collector,row.kind,str(row.value)))
    for row in ordered:
        origin = (row.origin,row.value)
        artifact = (row.source.digest,row.source.first,row.source.last,row.value)
        if origin not in seen_origins and artifact not in seen_artifacts:
            proofs.append(row)
        seen_origins.add(origin)
        seen_artifacts.add(artifact)
    return proofs


def evaluate(target, assertions, observations, coverage, *, built_at, now, authorized):
    """Ignore unscoped, non-admitted and wrong-modality data. No policy or receipt is written.

    The caller must resolve the target, build timestamp and expected assertions
    from the current approved catalog; authorized must affirm each exact record
    as read from the scoped ledger. A rendering-layer Boolean is not authority.
    """
    if (not isinstance(target,Target) or not isinstance(coverage,Coverage) or coverage.target != target
            or not _clock(built_at) or not _clock(now) or now < built_at or not callable(authorized)
            or not isinstance(assertions,tuple) or not 1 <= len(assertions) <= _LIMIT
            or not all(isinstance(item,ExpectedAssertion) and item.target == target for item in assertions)
            or len({item.id for item in assertions}) != len(assertions)
            or not isinstance(observations,tuple) or len(observations) > _LIMIT):
        raise ValueError("A complete, bounded verification request is required.")

    result = []
    for expected in sorted(assertions,key=lambda item:item.id):
        qualifying = _deduplicate(row for row in observations if coverage.available
                                 and _qualifies(row,expected,built_at=built_at,now=now)
                                 and authorized(row) is True)
        fresh = [row for row in qualifying if now-row.observed_at <= expected.max_age]
        old = [row for row in qualifying if now-row.observed_at > expected.max_age]
        values = {row.value for row in fresh}
        if not coverage.available:
            status, reason = "missing", "verification_unavailable"
        elif len(values) > 1:
            status, reason = "conflicting", "qualifying_records_disagree"
        elif values and expected.expected not in values:
            status, reason = "mismatch", "observed_value_differs"
        elif values and coverage.complete:
            status, reason = "pass", None
        elif not fresh and old:
            status, reason = "stale", "only_historical_proof"
        else:
            status, reason = "missing", "coverage_incomplete" if not coverage.complete else "qualifying_proof_missing"
        result.append({
            "id":expected.id, "expected":expected.expected, "unit":expected.unit, "category":expected.category,
            "status":status, "reason":reason, "evidence":[_proof(row) for row in fresh],
            "historical_evidence":[_proof(row) for row in old],
        })
    return {"state":"outcome_evaluation", "target":asdict(target), "coverage_complete":coverage.complete,
            "all_pass":all(item["status"] == "pass" for item in result), "checks":result}
