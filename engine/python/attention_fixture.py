"""Disposable installed attention replay; no real evidence or scanner is connected."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3

if __package__:
    from .attention_queue import AttentionQueue, Candidate, Source
else:
    from attention_queue import AttentionQueue, Candidate, Source

FIRST = 1780000000
POLICY = Source("guest-policy", "policy-r1", "line-2")
AMENDED = Source("guest-policy", "policy-r2", "line-2")
BILLING = Source("renewal-record", "billing-r1", "line-4")
INVITES = Candidate("earlier-invitations", 1, "Review earlier invitations?", 2, ("guest-rollout",), (POLICY,))
RENEWAL = Candidate("renewal", 1, "Verify the renewal date?", 3, ("billing-release",), (BILLING,))
UPDATED = replace(INVITES, revision=2, question="Do earlier invitations follow the new policy?", sources=(AMENDED,))


def read_unchecked():
    # Until the ordinary engine has a covered, authority-bound scanner, absence
    # is unknown, not proof of quiet. This read does not create a store.
    return {"state": "attention", "view": {
        "coverage": "not_checked", "last_verified": None, "quiet": False,
        "work": [], "deferred": [],
    }}


def replay(workspace, value):
    if not isinstance(value, dict) or set(value) != {"action"}:
        return {"state": "unavailable"}
    action = value["action"]
    if action not in ("seed", "defer", "repeat", "change", "fail"):
        return {"state": "unavailable"}
    path = Path(workspace) / "attention-fixture-v1.sqlite3"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return {"state": "unavailable"}
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            owner = object()
            allowed = {POLICY, AMENDED, BILLING}
            queue = AttentionQueue(db, ("fixture-product", "fixture-owner"), owner,
                                   coverage_max_age=300, visible=allowed.__contains__)
            schedule = {"seed": FIRST, "defer": FIRST+1, "repeat": FIRST+2,
                        "change": FIRST+3, "fail": FIRST+4}
            now = schedule[action]
            if action == "seed":
                queue.scan(owner, sequence=1, now=now, status="verified",
                           candidates=(INVITES, INVITES, INVITES, RENEWAL))
            elif action == "defer":
                queue.defer(owner, INVITES.cause, INVITES.revision, now=now, until=now+120,
                            note="Recheck after partner feedback.")
            elif action == "repeat":
                queue.scan(owner, sequence=2, now=now, status="verified",
                           candidates=(INVITES, INVITES, INVITES, RENEWAL))
            elif action == "change":
                queue.scan(owner, sequence=3, now=now, status="verified",
                           candidates=(UPDATED, UPDATED, UPDATED, RENEWAL))
            elif action == "fail":
                queue.scan(owner, sequence=4, now=now, status="failed")
            return {"state": "attention_fixture", "view": queue.view(now=now)}
    except (OSError, sqlite3.Error, ValueError):
        return {"state": "unavailable"}
