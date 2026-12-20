"""Scoped repair preview and replacement verification. No sender or policy writer."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re

if __package__:
    from .agent_reply import DIGEST, IDENT
else:
    from agent_reply import DIGEST, IDENT

_LOCATOR = re.compile(r"^[a-zA-Z0-9:_-]{1,96}#(?:text|L[1-9][0-9]{0,4}(?:-L[1-9][0-9]{0,4})?)$")
_FAILED = frozenset({"mismatch", "missing", "stale", "conflicting"})


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def _valid(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


@dataclass(frozen=True)
class RepairScope:
    workspace: str
    product: str
    decision: str
    case: str
    assertion: str
    environment: str

    def __post_init__(self):
        if not _valid(DIGEST, self.decision) or not all(
            _valid(IDENT, value) for value in (
                self.workspace, self.product, self.case, self.assertion, self.environment
            )
        ):
            raise ValueError("An exact correction scope is required.")


@dataclass(frozen=True)
class Evaluation:
    scope: RepairScope
    build: str
    receipt: str
    state: str
    evidence: tuple[str, ...]
    previous_build: str | None = None

    def __post_init__(self):
        if (not isinstance(self.scope, RepairScope) or not _valid(IDENT, self.build)
                or not _valid(DIGEST, self.receipt) or self.state not in _FAILED | {"pass"}
                or (self.previous_build is not None and not _valid(IDENT, self.previous_build))
                or type(self.evidence) is not tuple or len(self.evidence) > 8
                or not all(_valid(_LOCATOR, text) for text in self.evidence)
                or len(set(self.evidence)) != len(self.evidence)):
            raise ValueError("An exact assessed build result is required.")


@dataclass(frozen=True)
class Repair:
    failure: Evaluation
    invariant: str
    prior: tuple[str, ...]
    id: str


def preview_correction(scope, failure, invariant, proof_allowed, *, resolve, enabled=True):
    """Recheck the exact failed receipt and invariant against an authorized repository.

    The trusted resolver returns the exact current `(Evaluation, accepted_invariant)`
    for this scope and historical receipt, or None. A submitted object or a
    valid-looking digest alone is never treated as evidence.
    """
    if not enabled:
        return None
    if (not isinstance(failure, Evaluation) or failure.scope != scope or failure.state not in _FAILED
            or not isinstance(invariant, str) or not invariant.strip() or len(invariant) > 1000
            or "\x00" in invariant or not callable(proof_allowed) or not callable(resolve)
            or resolve(scope, failure.receipt) != (failure, invariant)):
        return None
    prior = tuple(ref for ref in failure.evidence if proof_allowed(scope, ref))
    job = _digest({"scope":asdict(scope), "failure":failure.receipt, "build":failure.build,
                   "invariant":invariant, "proof":prior})
    return Repair(failure, invariant, prior, f"repair-{job}")


def present(repair):
    """The preview exposes selected proof, never the raw result or excluded metadata."""
    return {"id":repair.id,"case":repair.failure.scope.case,"assertion":repair.failure.scope.assertion,
            "build":repair.failure.build,"failure":repair.failure.state,"invariant":repair.invariant,
            "proof":repair.prior,"proof_partial":len(repair.prior) < len(repair.failure.evidence),
            "can_send":False,"can_approve":False}


def replacement(repair, observation, *, live_scope, verify_result, proof_allowed):
    """Return one LocalJobs completion body, or no effect when scope/proof drifted.

    The caller keeps the original immutable record. Existing LocalJobs lease
    fencing and transaction own persistence and replay rejection. No implicit
    reassessment or commit is triggered by this function.
    """
    if (not isinstance(repair, Repair) or not isinstance(observation, Evaluation)
            or not callable(verify_result) or not callable(proof_allowed)
            or live_scope != repair.failure.scope or observation.scope != live_scope
            or observation.state != "pass" or observation.previous_build != repair.failure.build
            or observation.build == repair.failure.build or observation.receipt == repair.failure.receipt
            or any(not proof_allowed(live_scope, ref) for ref in repair.prior)
            or not observation.evidence or not all(proof_allowed(live_scope, ref) for ref in observation.evidence)
            or not verify_result(repair.failure) or not verify_result(observation)):
        return None
    return {"investigation":repair.id, "previous_receipt":repair.failure.receipt,
            "replacement_receipt":observation.receipt, "build":observation.build,
            "case":live_scope.case, "assertion":live_scope.assertion,
            "proof":list(observation.evidence), "policy_changed":False}
