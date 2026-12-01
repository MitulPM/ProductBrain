"""Pure relationship and applicability semantics for internal candidates.

No storage reads, path traversal, scope discovery or factual verification.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .attributes import SCOPE_AXES, _reference, validate_applicability
from .vocabulary import ENTITIES, PREDICATES

PREDICATE_BY_ID = MappingProxyType({entry.id: entry for entry in PREDICATES})
ENTITY_IDS = frozenset(entry.id for entry in ENTITIES)


@dataclass(frozen=True)
class Compatibility:
    classification: str
    reason: str


@dataclass(frozen=True)
class ScopeResult:
    status: str
    containment: str | None = None
    conditions: tuple = ()


def endpoint_compatibility(predicate, subject_type, object_type):
    """Assess type meaning, preserving legacy ambiguity as a diagnostic."""
    if predicate not in PREDICATE_BY_ID or "entity" in (subject_type, object_type):
        return Compatibility("requires_clarification", "Legacy or unclassified relationship")
    if subject_type not in ENTITY_IDS or object_type not in ENTITY_IDS:
        return Compatibility("incompatible", "Unknown endpoint type")
    entry = PREDICATE_BY_ID[predicate]
    if predicate == "SUPERSEDES" and (subject_type, object_type) != ("decision", "decision"):
        return Compatibility("incompatible", "Supersession requires two decisions")
    if subject_type in entry.preferred_subjects and object_type in entry.preferred_objects:
        return Compatibility("preferred", "Common subject and object roles")
    if (predicate == "RELATES_TO" or subject_type in entry.preferred_subjects
            or object_type in entry.preferred_objects):
        return Compatibility("permitted", "Use only with supporting context and evidence")
    return Compatibility("requires_clarification", "Explain how both endpoints play these roles")


def validate_relationship(predicate, subject, object_, *, epistemic_status,
                          scope=None, evidence_refs=()):
    """Validate an internal direct candidate; no guarantee of truth or scope match.

    Endpoints are (ID, type) tuples. An empty evidence tuple represents a missing
    link for inferred input only. References are opaque strings, never resolved here.
    """
    if not isinstance(predicate, str) or predicate not in PREDICATE_BY_ID:
        raise ValueError("Unknown predicate")
    for endpoint in (subject, object_):
        if not isinstance(endpoint, tuple) or len(endpoint) != 2:
            raise ValueError("Endpoint must be an (ID, type) tuple")
        _reference(endpoint[0], "endpoint ID")
        if not isinstance(endpoint[1], str) or endpoint[1] not in ENTITY_IDS:
            raise ValueError("Unknown endpoint type")
    if subject[0] == object_[0]:
        raise ValueError("Internal candidates require distinct endpoints")
    if epistemic_status not in ("source_explicit", "inferred"):
        raise ValueError("Invalid epistemic status")
    if not isinstance(evidence_refs, (tuple, list)):
        raise ValueError("Evidence references must be a list or tuple")
    for ref in evidence_refs:
        _reference(ref, "evidence reference")
    if epistemic_status == "source_explicit" and not evidence_refs:
        raise ValueError("Source-explicit relationship requires an evidence reference")
    if len(evidence_refs) != len(set(evidence_refs)):
        raise ValueError("Duplicate evidence reference")
    validate_applicability(scope)
    assessment = endpoint_compatibility(predicate, subject[1], object_[1])
    if assessment.classification == "incompatible":
        raise ValueError(assessment.reason)
    return assessment


def _constraints(scope, axis):
    if scope is None:
        return frozenset(), frozenset()
    return tuple(frozenset(scope.get(clause, {}).get(axis, ())) for clause in ("include", "exclude"))


def _unknown(scope):
    return scope is None or scope["state"] == "unspecified"


def _validate_domains(domains):
    for axis, values in domains.items():
        if not isinstance(values, (tuple, list, set, frozenset)):
            raise ValueError(f"{axis}: expected an explicit finite domain")
        validate_applicability({"state": "restricted", "include": {axis: list(values)}})


def _axis_constraints(scopes, domains):
    """Return resolved sets or nominal constraints for each axis."""
    for axis in SCOPE_AXES:
        constraints = [_constraints(scope, axis) for scope in scopes]
        if axis not in domains:
            yield axis, constraints, None
            continue
        domain = frozenset(domains[axis])
        for include, exclude in constraints:
            if not (include | exclude) <= domain:
                raise ValueError(f"{axis}: condition is outside the declared domain")
        yield axis, constraints, [(include or domain) - exclude for include, exclude in constraints]


def compare_scopes(left, right, *, domains=None, independent_axes=False):
    """Compare scope shapes with explicitly provided closed, single-valued domains.

    They must describe the same product boundary. Set overlap across independent
    axes is asserted only when that independence is supplied by the caller.
    """
    for scope in (left, right):
        validate_applicability(scope)
    domains = {} if domains is None else domains
    _validate_domains(domains)
    narrower_left = narrower_right = unresolved = disjoint = False
    for _, constraints, resolved in _axis_constraints((left, right), domains):
        a, b = constraints
        if resolved is not None:
            a_set, b_set = resolved
            disjoint |= not bool(a_set & b_set)
            narrower_left |= bool(b_set - a_set)
            narrower_right |= bool(a_set - b_set)
        elif a != b:
            if not any(a) or not any(b):
                narrower_left |= bool(any(a))
                narrower_right |= bool(any(b))
            else:
                unresolved = True
    if disjoint:
        return ScopeResult("disjoint")
    if _unknown(left) or _unknown(right):
        return ScopeResult("unknown")
    if unresolved:
        return ScopeResult("incomparable")
    if narrower_left and narrower_right:
        # One fully modeled axis is sufficient for an overlapping non-nested pair.
        active_axes = sum(any(any(clause) for clause in constraints)
                          for _, constraints, _ in _axis_constraints((left, right), domains))
        return ScopeResult("overlapping" if independent_axes or active_axes == 1 else "incomparable")
    if narrower_left or narrower_right:
        return ScopeResult("contained", "left_in_right" if narrower_left else "right_in_left")
    return ScopeResult("equivalent")


def relationship_scope(predicate, subject, relation, object_, *, domains=None, independent_axes=False):
    """Assess three-way applicability without broadening it or deriving new edges.

    Cross-scope predicates preserve the separate envelopes. Comparable predicates
    require a further assertion-level comparison even for a shared scope.
    """
    policy = PREDICATE_BY_ID[predicate].scope_policy
    scopes = (subject, relation, object_)
    for scope in scopes:
        validate_applicability(scope)
    domains = {} if domains is None else domains
    _validate_domains(domains)
    unresolved = False
    conditions = []
    for axis, constraints, resolved in _axis_constraints(scopes, domains):
        if policy == "cross_scope":
            continue
        active = {value for value in constraints if any(value)}
        if resolved is not None:
            common = frozenset.intersection(*resolved)
            if not common:
                return ScopeResult("disjoint")
            if common != frozenset(domains[axis]):
                conditions.append((axis, tuple(sorted(common)), ()))
        elif len(active) > 1:
            unresolved = True
        elif active:
            include, exclude = next(iter(active))
            conditions.append((axis, tuple(sorted(include)), tuple(sorted(exclude))))
    if policy == "cross_scope":
        return ScopeResult("cross_scope")
    if any(_unknown(scope) for scope in scopes):
        return ScopeResult("unknown")
    if unresolved:
        return ScopeResult("incomparable")
    if len(conditions) > 1 and not independent_axes:
        def contained(scope, other):
            comparison = compare_scopes(scope, other, domains=domains)
            return comparison.status == "equivalent" or comparison.containment == "left_in_right"

        # An already expressed conjunction needs no new independence assumption.
        if not any(all(contained(scope, other) for other in scopes) for scope in scopes):
            return ScopeResult("incomparable")
    return ScopeResult("restricted" if conditions else "universal", conditions=tuple(conditions))
