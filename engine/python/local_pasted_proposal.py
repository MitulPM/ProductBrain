"""Owner-only staging for pasted wording. This is not an agent submission."""
from contextlib import closing
import json
import os
import sqlite3
import stat
from uuid import uuid4

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_build_target import _digest, active_identity
    from .check_review_owner import CheckReviewOwner
    from .draft_store import DraftConflict, DraftStore, _readonly, _validated_body
    from .evidence_api import _private_file
    from .local_implementation_packet import preview_implementation_packet
    from .local_jobs import _transaction
    from .local_proposal_staging import project_pending_outcome
else:
    from approval_owner import ApprovalOwner
    from approved_build_target import _digest, active_identity
    from check_review_owner import CheckReviewOwner
    from draft_store import DraftConflict, DraftStore, _readonly, _validated_body
    from evidence_api import _private_file
    from local_implementation_packet import preview_implementation_packet
    from local_jobs import _transaction
    from local_proposal_staging import project_pending_outcome

_FILENAME = "owner-pasted-proposals-v1.sqlite3"
_UNAVAILABLE = {"state": "unavailable"}
_CHOICE = "stage_pasted_wording"


def _valid_outcome(value):
    return type(value) is str and 0 < len(value) <= 1024 and bool(value.strip()) and "\0" not in value


def _scope(owner, drafts, request):
    if (type(request) is not dict or set(request) != {"packet", "packet_digest"}
            or not isinstance(owner, ApprovalOwner) or not isinstance(drafts, DraftStore)):
        raise ValueError()
    packet_request = request["packet"]
    preview = preview_implementation_packet(owner, packet_request)
    if preview["state"] != "implementation_packet" or preview["packet_digest"] != request["packet_digest"]:
        raise ValueError()
    accepted = CheckReviewOwner(owner)._resolve(packet_request["product"], packet_request["case_id"])
    workspace, product, case, receipt, version, selection = active_identity(accepted)
    if (packet_request["baseline_receipt"], packet_request["baseline_version"]) != (receipt, version):
        raise ValueError()
    basis = accepted["selection"]["basis"]
    draft = drafts.read(product, basis["draft"])
    if (draft is None or draft["revision"] != basis["draft_revision"] or draft["receipt"] != basis["draft_receipt"]
            or draft["body"]["active_case"] != case):
        raise ValueError()
    return ({"workspace":workspace, "product":product, "case":case, "draft":basis["draft"],
            "draft_revision":draft["revision"], "draft_receipt":draft["receipt"], "approval_receipt":receipt,
            "approval_version":version, "selection_digest":selection, "packet_digest":preview["packet_digest"]}, accepted, draft)


def _row(db, key, binding):
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise ValueError()
    value = db.execute("SELECT scope, wording, receipt FROM proposed_outcomes WHERE scope_key=?", (key,)).fetchone()
    if value is not None and (value[0] != binding or not _valid_outcome(value[1])):
        raise ValueError()
    return value


def pasted_proposal(owner, drafts, request, *, submission=None):
    """Read or stage within one authenticated, serialized owner action.

    The private workspace and open DraftStore come from the owner service.
    No renderer destination, file, agent identity or grant is accepted.
    """
    try:
        scope, _, _ = _scope(owner, drafts, request)
        key = _digest({"kind":"pasted-outcome-v1", "scope":scope})
        binding = json.dumps(scope, sort_keys=True, separators=(",", ":"))
        path = _private_file(owner.root, _FILENAME)
        if submission is not None:
            if (type(submission) is not dict or set(submission) != {"choice", "outcome"}
                    or submission["choice"] != _CHOICE or not _valid_outcome(submission["outcome"])):
                return _UNAVAILABLE.copy()
            if not path.exists():
                with os.fdopen(os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600), "wb"):
                    pass
        if submission is None and not path.exists():
            return {"state":"no-pasted-proposal"}
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid():
            return _UNAVAILABLE.copy()
        if submission is None:
            # Passive lookup neither creates a journal nor changes its schemas.
            with closing(_readonly(path)) as db:
                value = _row(db, key, binding)
        else:
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                with _transaction(db):
                    if (db.execute("PRAGMA user_version").fetchone() == (0,)
                            and db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchone() is None):
                        db.execute("CREATE TABLE proposed_outcomes (scope_key TEXT PRIMARY KEY, scope TEXT NOT NULL,"
                                   " wording TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE) WITHOUT ROWID")
                        db.execute("PRAGMA user_version=1")
                    value = _row(db, key, binding)
                    if value is None:
                        value = (binding, submission["outcome"], uuid4().hex)
                        db.execute("INSERT INTO proposed_outcomes VALUES (?,?,?,?)", (key, *value))
                    if value[1] != submission["outcome"]:
                        return _UNAVAILABLE.copy()
        if value is None:
            return {"state":"no-pasted-proposal"}
        return {"state":"pending-review", "origin":"owner-pasted-unverified",
                "outcome":value[1], "receipt":value[2]}
    except (KeyError, ValueError, TypeError, AttributeError, sqlite3.Error, OSError):
        return _UNAVAILABLE.copy()


def review_pasted_proposal(owner, drafts, request, *, choice=None):
    """Compare or intentionally replace one outcome in the normal draft, not approval."""
    try:
        scope, accepted, draft = _scope(owner, drafts, request)
        saved = pasted_proposal(owner, drafts, request)
        if saved["state"] != "pending-review":
            return saved if choice is None else _UNAVAILABLE.copy()
        projected = project_pending_outcome(accepted, saved["outcome"])
        if projected["wording"] == "unchanged":
            return projected if choice is None else _UNAVAILABLE.copy()
        digest = _digest({"kind":"pasted-draft-review-v1", "scope":scope,
                          "pending_receipt":saved["receipt"], "outcome":saved["outcome"]})
        if choice is None:
            return {"state":"draft-review-required", "review_digest":digest, "comparison":projected}
        if choice != {"choice":"use_proposal_in_draft", "review_digest":digest}:
            return _UNAVAILABLE.copy()
        body = _validated_body(draft["body"])
        body["cases"] = [{**case, "outcome":saved["outcome"]} if case["id"] == scope["case"] else case
                         for case in body["cases"]]
        return {"state":"saved-to-draft", "draft":drafts.save(
            draft["product"], draft["draft"], draft["revision"], body)}
    except (DraftConflict, KeyError, ValueError, TypeError, AttributeError, sqlite3.Error, OSError):
        return _UNAVAILABLE.copy()


def owner_proposal_action(owner, operation, payload):
    """Dispatch only after the existing desktop owner authentication."""
    if not isinstance(owner, ApprovalOwner) or type(payload) is not dict:
        return _UNAVAILABLE.copy()
    extras = {"stage_pasted_proposal": {"submission"}, "review_pasted_proposal": set(),
              "adopt_pasted_proposal": {"choice"}}
    if operation not in extras or set(payload) != {"selection"} | extras[operation]:
        return _UNAVAILABLE.copy()
    try:
        path = _private_file(owner.root, "drafts-v1.sqlite3")
        if not path.is_file():
            return _UNAVAILABLE.copy()
        # Opening the ordinary store is not used to repair or create schema.
        with closing(_readonly(path)) as check:
            if check.execute("PRAGMA user_version").fetchone() != (1,):
                return _UNAVAILABLE.copy()
        with closing(DraftStore(path)) as drafts:
            if operation == "stage_pasted_proposal":
                if type(payload["submission"]) is not dict:
                    return _UNAVAILABLE.copy()
                return pasted_proposal(owner, drafts, payload["selection"], submission=payload["submission"])
            if operation == "adopt_pasted_proposal" and type(payload["choice"]) is not dict:
                return _UNAVAILABLE.copy()
            return review_pasted_proposal(owner, drafts, payload["selection"], choice=payload.get("choice"))
    except (OSError, ValueError, sqlite3.Error):
        return _UNAVAILABLE.copy()
