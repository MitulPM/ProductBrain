"""Read-only glue for a separately reviewed check bound to one active decision.

Callers must resolve current approval, explicit check review, and measured
build identity from their authenticated owner/runner registries. This module
does not create any of those authorities, parse product prose, admit an
artifact, accept a renderer path, or write product knowledge.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

if __package__:
    from .implementation_evidence import Target
    from .outcome_evaluation import ExpectedAssertion, ProofRule
else:
    from implementation_evidence import Target
    from outcome_evaluation import ExpectedAssertion, ProofRule

_ID=re.compile(r"[0-9a-f]{32}\Z")
_SHA=re.compile(r"[0-9a-f]{64}\Z")
_KEY=re.compile(r"[A-Za-z0-9:_-]{1,92}\Z")


def _valid(regex,value):
    return isinstance(value,str) and regex.fullmatch(value) is not None


def _digest(data):
    raw=json.dumps(data,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(",",":")).encode("ascii")
    if len(raw)>400_000:
        raise ValueError("Decision binding exceeds its budget.")
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class ReviewedChecks:
    """Trusted owner-receipt projection, not a renderer request."""
    baseline_receipt: str
    baseline_version: int
    selection_digest: str
    check_receipt: str
    expected_seats: int
    expected_comment: bool

    def __post_init__(self):
        if (not _valid(_ID,self.baseline_receipt) or not _valid(_ID,self.check_receipt)
                or not _valid(_SHA,self.selection_digest) or type(self.baseline_version) is not int
                or self.baseline_version < 1 or type(self.expected_seats) is not int
                or not 0 <= self.expected_seats <= 999_999 or type(self.expected_comment) is not bool):
            raise ValueError("A separately reviewed, explicit comment and paid-seat check is required.")


@dataclass(frozen=True)
class ObservedBuild:
    """Trusted runner projection of the artifact it actually observed."""
    artifact_digest: str
    environment: str
    run: str
    built_at: int

    def __post_init__(self):
        if (not _valid(_SHA,self.artifact_digest) or not _valid(_KEY,self.environment)
                or not _valid(_ID,self.run) or type(self.built_at) is not int or not 0 <= self.built_at < 2**53):
            raise ValueError("Select an exact measured build run and environment.")


def active_identity(accepted):
    if type(accepted) is not dict or accepted.get("state")!="accepted":
        raise ValueError("An active approved decision is required.")
    try:
        basis=accepted["selection"]["basis"]
        workspace,product,case=(basis[field] for field in ("incarnation","product","case_id"))
        receipt,version=accepted["receipt"],accepted["version"]
        if not all(_valid(_ID,v) for v in (workspace,product,case,receipt)) or type(version) is not int or version<1:
            raise ValueError("The approval identity is incomplete.")
        return workspace,product,case,receipt,version,_digest(accepted["selection"])
    except (KeyError,TypeError) as exc:
        raise ValueError("The approval snapshot is incomplete.") from exc


def bind(accepted, checks, build):
    """Build exactly two independent assertions, without admitting observations."""
    workspace,product,case,receipt,version,selection=active_identity(accepted)
    if (not isinstance(checks,ReviewedChecks) or not isinstance(build,ObservedBuild)
            or (checks.baseline_receipt,checks.baseline_version,checks.selection_digest)!=(receipt,version,selection)):
        raise ValueError("The reviewed checks do not bind the active approval.")
    decision_hash=_digest({"format":"approved-build-checks-v1","receipt":receipt,"version":version,
                           "selection":selection,"check_receipt":checks.check_receipt,
                           "comment":checks.expected_comment,"seats":checks.expected_seats})
    environment=_digest({"format":"observed-build-environment-v1","environment":build.environment,"run":build.run})
    target=Target(workspace,product,decision_hash,case,build.artifact_digest,environment)
    return target, (
        ExpectedAssertion(target,"comment",checks.expected_comment,"boolean","interaction",60_000,
                          (ProofRule("machine_checked","comment-readback","interaction-record"),)),
        ExpectedAssertion(target,"billing",checks.expected_seats,"seats","billing",60_000,
                          (ProofRule("machine_checked","billing-readback","seat-record"),)),
    )
