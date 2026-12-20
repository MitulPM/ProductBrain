"""Tie the installed synthetic manual handoff, review and reply to one saved case."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .agent_reply import Binding
    from .agent_reply_fixture import linked
    from .continuity_fixture import CASE
    from .draft_store import DraftStore
    from .investigation import STORE, prepare
    from .local_jobs import LocalJobs
    from .material_review_fixture import action as review
else:
    from agent_reply import Binding
    from agent_reply_fixture import linked
    from continuity_fixture import CASE
    from draft_store import DraftStore
    from investigation import STORE, prepare
    from local_jobs import LocalJobs
    from material_review_fixture import action as review


def exercise(workspace, incarnation):
    try:
        return _exercise(Path(workspace), incarnation)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return {"state":"unavailable"}


def _exercise(root, incarnation):
    draft = root / "drafts-v1.sqlite3"
    outbox = root / STORE
    for path in (draft, outbox):
        if path.is_symlink() or not path.is_file():
            return {"state":"unavailable"}
    with closing(DraftStore(draft)) as db:
        before = db.initial()
    case = before["body"]["active_case"]
    if case != CASE:
        return {"state":"unavailable"}
    ask = {"product":before["product"], "draft":before["draft"],
           "revision":before["revision"], "case":case}
    handoff = prepare(root, ask)
    if handoff.get("state") != "prepared":
        return {"state":"unavailable"}
    with closing(sqlite3.connect(outbox,isolation_level=None)) as db:
        item = LocalJobs(db).describe(handoff["id"])
    owner = review(root, {"action":"preview"})["previous"]
    if (not item or item["input"]["selection"] != ask or item["input"]["destination"] != "manual"
            or owner["review"]["subject"] != case or owner["answer"] != "exclude-earlier-invitations"):
        return {"state":"unavailable"}
    binding = Binding(incarnation, before["product"], before["revision"],
                      item["input"]["packet_digest"], "local-fixture-agent", (case,))
    outcome = linked(root, binding, handoff["id"])
    with closing(DraftStore(draft)) as db:
        after = db.initial()
    return {"state":"paired_entrances_fixture", "case":case, "manual":True,
            "owner_receipt": owner["receipt"], "work":handoff["id"],
            "scope": before == after and "This preview has not been sent" in handoff["packet"],
            "one_evidence_receipt": outcome.get("one_effect") is True,
            "stale_denied": outcome.get("expired") is True and outcome.get("crossed") is True,
            "no_agent_approval": outcome.get("approval_refused") is True}
