"""Disposable app-owned proposal seam; not IPC, host launch, or approval."""
from copy import deepcopy
from uuid import uuid4
if __package__:
    from .agent_reply import Binding, Replies, ReplyUnavailable, Session
    from .approved_build_target import _digest, active_identity
    from .draft_store import DraftConflict, DraftStore, _validated_body
    from .local_jobs import Lease, JobUnavailable
    from .local_approval_store import _metadata
else:
    from agent_reply import Binding, Replies, ReplyUnavailable, Session
    from approved_build_target import _digest, active_identity
    from draft_store import DraftConflict, DraftStore, _validated_body
    from local_jobs import Lease, JobUnavailable
    from local_approval_store import _metadata


def _resolved_scope(resolve, work):
    try:
        binding, accepted = resolve(work)
        workspace, product, case, receipt, version, digest = active_identity(accepted)
        revision = accepted["selection"]["basis"]["draft_revision"]
        # Investigation Binding.revision refers to the saved draft, not approval version.
        if (not isinstance(binding, Binding) or type(revision) is not int or revision < 1
                or (binding.workspace, binding.product, binding.cases, binding.revision)
                != (workspace, product, (case,), revision)):
            raise ValueError()
        scope = {"kind":"typed-outcome-proposal-v1", "context":binding.describe(),
                 "baseline":{"receipt":receipt, "version":version, "selection_digest":digest}}
        return binding, scope, case
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise ReplyUnavailable("Proposal unavailable.") from exc


def read_owner_candidate(jobs, resolve, work):
    """Read only within the serialized, authenticated owner boundary.

    resolve(work) must independently resolve the currently selected case and
    exact packet. Do not expose this function or its resolver to a host.
    """
    try:
        _, live, case = _resolved_scope(resolve, work)
        exact, recovered = jobs.describe(work), jobs.recover(work)
        if exact is None or recovered is None or exact["input_digest"] != recovered["input_digest"]:
            return {"state":"unavailable"}
        stored = exact["input"]
        if set(stored) != set(live) | {"session"} or any(stored[k] != v for k, v in live.items()):
            return {"state":"unavailable"}
        value = recovered["result"]
        if (set(value) != {"state","scope","claim","case","outcome"} or value["state"] != "pending-review"
                or value["scope"] != stored or value["case"] != case or not _valid_outcome(value["outcome"])):
            return {"state":"unavailable"}
        return {"state":"pending-review", "candidate":{"outcome":value["outcome"]}}
    except (JobUnavailable, ValueError, KeyError, TypeError):
        return {"state":"unavailable"}


def compare_owner_candidate(jobs, resolve, work):
    """A single serialized owner snapshot. No approval or draft write.

    The caller, not a renderer or an agent, resolves the exact selected work,
    trusted product/case context, and active approval. The candidate supplies
    only proposed wording, never its conditions or approved authority.
    """
    unavailable = {"state": "unavailable"}
    try:
        snapshot = resolve(work)
        if snapshot is None:
            return unavailable
        _, accepted = snapshot
        pending = read_owner_candidate(jobs, lambda key: snapshot if key == work else None, work)
        if pending["state"] != "pending-review":
            return unavailable
        return project_pending_outcome(accepted, pending["candidate"]["outcome"])
    except (JobUnavailable, ValueError, KeyError, TypeError, AttributeError):
        return unavailable


def project_pending_outcome(accepted, proposed):
    """Display pending wording without asserting effects or granting approval."""
    metadata = accepted["selection"]["metadata"]
    _metadata(metadata)
    current = metadata["outcome"]
    return {
        "state": "pending-proposal-comparison",
        "approved": {"version": accepted["version"], "outcome": current,
                     "conditions": [dict(condition) for condition in metadata["conditions"]]},
        "proposal": {"status": "not-approved", "outcome": proposed},
        "wording": "unchanged" if current == proposed else "changed",
        "protections": {"owner_state": metadata["protections"]["state"],
                        "owner_items": list(metadata["protections"]["items"]),
                        "proposal_preservation": "unverified"},
        "exclusions": {"owner_state": metadata["exclusions"]["state"],
                       "owner_items": list(metadata["exclusions"]["items"]),
                       "proposal_applicability": "unverified"},
        "questions": {"owner_state": metadata["questions"]["state"],
                      "owner_items": list(metadata["questions"]["items"]),
                      "proposal_resolution": "unverified"},
    }


def plan_owner_draft_adoption(jobs, resolve, work, read_current, *, review_choice=None, review_digest=None):
    """Prepare one explicit draft adoption; never write or approve anything.

    From the same serialized owner lane, compare the trusted active case and
    current full saved draft. A caller may submit the returned body to the
    normal revision-checked draft save, then request approval separately.
    None of this may be called as a host or made an agent effect.
    """
    unavailable = {"state": "unavailable"}
    try:
        snapshot = resolve(work)
        if snapshot is None:
            return unavailable
        _, accepted = snapshot
        review = compare_owner_candidate(jobs, lambda key: snapshot if key == work else None, work)
        if review["state"] != "pending-proposal-comparison" or review["wording"] != "changed":
            return unavailable
        _, product, case, baseline_receipt, version, selection_digest = active_identity(accepted)
        basis = accepted["selection"]["basis"]
        saved = read_current()
        identity = (product, basis["draft"], basis["draft_revision"], basis["draft_receipt"])
        fields = ("product", "draft", "revision", "receipt")
        if tuple(saved[key] for key in fields) != identity:
            return unavailable
        body = _validated_body(deepcopy(saved["body"]))
        index = next(i for i,item in enumerate(body["cases"]) if item["id"] == case)
        selected = body["cases"][index]
        if {key: selected[key] for key in ("name", "condition", "outcome")} != basis["draft_case"]:
            return unavailable
        proposal = review["proposal"]["outcome"]
        digest = _digest({"format":"owner-draft-adoption-v1","work":work,
            "context":snapshot[0].describe(),"baseline":[baseline_receipt,version,selection_digest],
            "head":identity,"case":case,"body":body,"outcome":proposal})
        if review_choice is None and review_digest is None:
            return {"state":"draft-review-required","review_digest":digest,"comparison":review}
        if review_choice != "use_proposal_in_draft" or review_digest != digest:
            return unavailable
        body["cases"][index] = {**selected, "outcome": proposal}
        return {"state":"draft-save-selection","expected":dict(zip(fields,identity)),"body":_validated_body(body)}
    except (JobUnavailable, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return unavailable


def save_owner_proposal_to_draft(jobs, resolve, work, drafts, choice):
    """Apply one owner-reviewed change in the serialized owner service.

    Return only the ordinary draft save receipt, never an approval, and
    do not speculate about a lost reply. The next owner read must reconcile
    the saved draft before offering review again. No host may call this.
    """
    unavailable = {"state": "unavailable"}
    if (not isinstance(drafts, DraftStore) or type(choice) is not dict
            or set(choice) != {"choice", "review_digest"}
            or choice["choice"] != "use_proposal_in_draft"):
        return unavailable
    try:
        _, accepted = snapshot = resolve(work)
        _, product, _, _, _, _ = active_identity(accepted)
        draft = accepted["selection"]["basis"]["draft"]
    except (JobUnavailable, ValueError, TypeError, AttributeError, KeyError):
        return unavailable
    intended = plan_owner_draft_adoption(
        jobs, lambda key: snapshot if key == work else None, work,
        lambda: drafts.read(product, draft),
        review_choice=choice["choice"], review_digest=choice["review_digest"],
    )
    if intended["state"] != "draft-save-selection":
        return unavailable
    expected = intended["expected"]
    try:
        persisted = drafts.save(expected["product"], expected["draft"], expected["revision"], intended["body"])
    except DraftConflict:
        return unavailable
    return {"state": "saved-to-draft", "draft": persisted}


def _valid_outcome(value):
    return type(value) is str and bool(value.strip()) and "\0" not in value and len(value) <= 1024


class ProposalStaging(Replies):
    """Trusted owner serializes this with approval reads/mutations.

    resolve(work) returns (Binding, accepted approval) only after resolving
    eligible work and approved applicability. Unresolved effects return None.
    """
    def __init__(self, jobs, resolve, session):
        if not isinstance(session, Session):
            raise ReplyUnavailable("Proposal unavailable.")
        super().__init__(jobs, resolve)
        self.session = session
        self.session_id = uuid4().hex

    def _live(self, work):
        binding, scope, case = _resolved_scope(self.current, work)
        return binding, {**scope, "session":self.session_id}, case

    def open(self, work):
        binding, scope, _ = self._live(work)
        self._session(self.session, binding, "stage-proposal")
        return self.jobs.enqueue(work, scope)

    def submit(self, session, lease, frame):
        if session is not self.session or not self.intake or not isinstance(lease, Lease) or self.jobs.now() >= lease.expires:
            raise ReplyUnavailable("Proposal unavailable.")
        binding, scope, case = self._live(lease.job)
        self._session(session, binding, "stage-proposal")
        if (lease.body != scope or type(frame) is not dict
                or set(frame) != {"work","claim","packet","case","outcome"}
                or frame["work"] != lease.job or type(frame["claim"]) is not int or frame["claim"] != lease.fence
                or frame["case"] != case or frame["packet"] != binding.packet):
            raise ReplyUnavailable("Proposal unavailable.")
        outcome = frame["outcome"]
        if not _valid_outcome(outcome):
            raise ReplyUnavailable("Proposal unavailable.")
        value = {"state":"pending-review", "scope":scope, "claim":lease.fence,
                 "case":case, "outcome":outcome}
        prior = self.jobs.recover(lease.job)
        if prior is not None:
            if prior["input_digest"] != lease.input_digest or prior["result"] != value:
                raise ReplyUnavailable("Proposal unavailable.")
            return {"state":"pending-review", "receipt":prior["receipt"]}
        try:
            result = self.jobs.complete(lease, value)
        except (JobUnavailable, ValueError) as exc:
            raise ReplyUnavailable("Proposal unavailable.") from exc
        return {"state":"pending-review", "receipt":result}
