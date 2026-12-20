"""Compare bounded, already-authorized behavior revisions. Never executes or approves."""

from dataclasses import asdict, dataclass
import re

_ID = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z")
_REFERENCE = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
_LIMIT = 64
_FIELDS = ("cohort", "conditions", "action", "outcome", "forbidden_effects", "dependencies")


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _text(value, limit=512):
    return isinstance(value, str) and 1 <= len(value) <= limit and value.strip() and "\x00" not in value


def _names(values, *, test=_id, limit=24):
    return (isinstance(values, tuple) and len(values) <= limit and all(map(test, values))
            and len(set(values)) == len(values))


@dataclass(frozen=True, order=True)
class EvidenceRef:
    reference: str
    start_line: int
    end_line: int

    def __post_init__(self):
        if (not isinstance(self.reference, str) or not _REFERENCE.fullmatch(self.reference)
                or type(self.start_line) is not int or type(self.end_line) is not int
                or not 1 <= self.start_line <= self.end_line <= 20000):
            raise ValueError("An exact evidence locator is required.")


def _citations(values):
    return (isinstance(values, tuple) and len(values) <= 12
            and all(isinstance(value, EvidenceRef) for value in values)
            and len(set(values)) == len(values))


@dataclass(frozen=True)
class Case:
    id: str
    label: str
    cohort: str | None
    conditions: tuple[str, ...] | None
    action: str | None
    outcome: str | None
    forbidden_effects: tuple[str, ...] | None
    evidence: tuple[EvidenceRef, ...] = ()
    dependencies: tuple[str, ...] = ()

    def __post_init__(self):
        if (not _id(self.id) or not _text(self.label)
                or (self.cohort is not None and not _id(self.cohort))
                or (self.conditions is not None and not _names(self.conditions, test=_text))
                or (self.action is not None and not _text(self.action))
                or (self.outcome is not None and not _text(self.outcome))
                or (self.forbidden_effects is not None and not _names(self.forbidden_effects))
                or not _citations(self.evidence)
                or not _names(self.dependencies) or self.id in self.dependencies):
            raise ValueError("An explicit behavior case is required.")


@dataclass(frozen=True)
class Snapshot:
    product: str
    feature: str
    revision: str
    # Same explicit authorized comparison population, not a repository-wide wildcard.
    scope: str | None
    # Complete is a trusted caller attestation for the named population, never inferred from rows.
    complete: bool
    cases: tuple[Case, ...]

    def __post_init__(self):
        if (not all(map(_id, (self.product, self.feature, self.revision)))
                or (self.scope is not None and not _id(self.scope)) or type(self.complete) is not bool
                or not isinstance(self.cases, tuple) or len(self.cases) > _LIMIT
                or not all(isinstance(case, Case) for case in self.cases)
                or len({case.id for case in self.cases}) != len(self.cases)):
            raise ValueError("An unambiguous scoped revision is required.")


@dataclass(frozen=True)
class Control:
    id: str
    label: str
    case_ids: tuple[str, ...]
    product: str
    feature: str
    forbidden_effect: str | None = None
    required_outcome: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()

    def __post_init__(self):
        if (not all(map(_id, (self.id, self.product, self.feature))) or not _text(self.label)
                or not _names(self.case_ids) or not self.case_ids
                or (self.forbidden_effect is not None and not _id(self.forbidden_effect))
                or (self.required_outcome is not None and not _text(self.required_outcome))
                or (self.forbidden_effect is None and self.required_outcome is None)
                or not _citations(self.evidence)):
            raise ValueError("An explicit protected control is required.")


def _wire(case):
    if case is None:
        return None
    row = asdict(case)
    for field in ("conditions", "forbidden_effects", "dependencies"):
        values = row[field]
        row[field] = None if values is None else sorted(values)
    row["evidence"] = [asdict(ref) for ref in sorted(case.evidence)]
    return row


def _unknown(case):
    for field in ("cohort", "action", "outcome", "conditions", "forbidden_effects"):
        if getattr(case, field) is None:
            return field + "_not_recorded"
    return None


def compare(base: Snapshot, proposal: Snapshot, controls: tuple[Control, ...] = (), *, mode="semantic"):
    """Return read-only semantic or raw comparison over the same authorized population.

    The caller supplies already-authorized facts and controls. This module is not a
    scope resolver, evidence verifier, stale-write guard, or approval boundary.
    """
    if mode not in ("semantic", "raw"):
        raise ValueError("Unsupported comparison mode.")
    if not isinstance(base, Snapshot) or not isinstance(proposal, Snapshot):
        raise ValueError("Two immutable revisions are required.")
    if (base.product, base.feature) != (proposal.product, proposal.feature):
        return {"state": "unavailable"}
    if base.scope is not None and proposal.scope is not None and base.scope != proposal.scope:
        return {"state": "incomparable", "reason": "different_comparison_populations"}
    if (not isinstance(controls, tuple) or len(controls) > _LIMIT
            or not all(isinstance(control, Control) for control in controls)
            or len({control.id for control in controls}) != len(controls)):
        raise ValueError("Protected control IDs must be unambiguous.")
    if any((control.product, control.feature) != (base.product, base.feature) for control in controls):
        return {"state": "unavailable"}
    anchored = {"product": base.product, "feature": base.feature,
                "base_revision": base.revision, "proposal_revision": proposal.revision,
                "authority": "comparison_only"}
    lhs = {case.id: case for case in base.cases}
    rhs = {case.id: case for case in proposal.cases}
    joined = sorted(lhs.keys() | rhs.keys())
    if mode == "raw":
        return {"state": "raw", **anchored, "semantic_available": False, "rows": [
            {"id": key, "before": _wire(lhs.get(key)), "after": _wire(rhs.get(key))} for key in joined
        ]}
    rows, blockers = [], []
    same_scope = base.scope is not None and base.scope == proposal.scope
    if not same_scope or not (base.complete and proposal.complete):
        blockers.append({"id": "coverage", "kind": "scope",
                         "reason": "comparison_scope_unknown" if not same_scope else "comparison_coverage_incomplete"})
    for key in joined:
        before, after = lhs.get(key), rhs.get(key)
        current = after or before
        dependencies = sorted(set(before.dependencies if before else ()) | set(after.dependencies if after else ()))
        reason, changed = None, []
        if not same_scope:
            reason = "comparison_scope_unknown"
        else:
            reason = (_unknown(after) if after else None) or (_unknown(before) if before else None)
        if reason is None and ((before is None and not base.complete) or (after is None and not proposal.complete)):
            reason = "comparison_coverage_incomplete"
        if reason:
            classification = "unknown"
            blockers.append({"id": key, "kind": "case", "reason": reason})
        elif before is None:
            classification = "added"
        elif after is None:
            classification = "removed"
        else:
            # Multi-value behavioral qualifiers are sets; ordering is presentation only.
            a, b = _wire(before), _wire(after)
            changed = [field for field in _FIELDS if a[field] != b[field]]
            classification = "changed" if changed else "wording_only" if before.label != after.label else "unchanged"
        rows.append({"id": key, "label": current.label, "before": _wire(before), "after": _wire(after),
                     "classification": classification, "changed_fields": changed,
                     "reason": reason, "dependencies": dependencies})
        if after and any(dependency not in rhs for dependency in after.dependencies):
            blockers.append({"id": key, "kind": "case", "reason": "dependency_not_in_proposal"})
    protected = []
    for control in sorted(controls, key=lambda item: item.id):
        state = "preserved"
        for key in control.case_ids:
            old, new = lhs.get(key), rhs.get(key)
            if not same_scope or old is None or new is None or _unknown(old) or _unknown(new):
                state = "unresolved" if state == "preserved" else state
                continue
            if (old.cohort, old.action, set(old.conditions)) != (new.cohort, new.action, set(new.conditions)):
                # Changed applicability cannot establish a control for the former cohort.
                state = "unresolved" if state == "preserved" else state
                continue
            if ((control.required_outcome is not None and new.outcome != control.required_outcome)
                    or (control.forbidden_effect is not None and control.forbidden_effect not in new.forbidden_effects)):
                state = "violated"  # Proposed rule omits/contradicts control, not proof of observed harm.
        protected.append({"id": control.id, "label": control.label, "case_ids": sorted(control.case_ids),
                          "state": state, "forbidden_effect": control.forbidden_effect,
                          "evidence": [asdict(ref) for ref in sorted(control.evidence)]})
        if state != "preserved":
            blockers.append({"id": control.id, "kind": "control", "reason": "control_" + state})
    return {"state":"diff", **anchored, "rows":rows, "controls":protected, "blockers":blockers}
