"""Bounded read-only Product overview for the authenticated desktop."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file
    from .product_projection import ScopedRecord, View, project
else:
    from draft_store import DraftStore
    from evidence_api import _private_file
    from product_projection import ScopedRecord, View, project

_REQUEST = re.compile(r"[0-9a-f]{16,64}\Z")


def _fixture():
    return (
        ScopedRecord("fixture-a", "a-obs", "1", "observation", "Request to add free guests",
                     observations=(View("note-a#text", "One customer asked for free guest access."),)),
        ScopedRecord("fixture-b", "b-feature", "1", "feature", "Duplicate-file detection",
                     approved_intent=(View("receipt-b", "Keep same-named files from different origins."),),
                     implementation=(View("build-b", "Compare exact origin before deduplication."),),
                     checks=(View("check-b", "Same-named files from two plans stayed separate."),)),
    )


def action(workspace, value, *, is_fixture=False):
    if (not isinstance(value, dict) or value.keys() != {"scope", "request"}
            or not isinstance(value["request"], str) or not _REQUEST.fullmatch(value["request"])):
        return {"state":"unavailable"}
    scope = value["scope"]
    if is_fixture and scope in ("fixture-a", "fixture-b"):
        return {"state":"overview", "scope":scope, "focus":None, **project(_fixture(), scope, value["request"])}
    if scope != "current":
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), "drafts-v1.sqlite3")
        if not path.exists():
            return {"state":"unavailable"}
        with closing(DraftStore(path)) as store:
            active = store.initial()
        # A saved decision draft is navigation context, never taxonomy input
        # or evidence. An ordinary workspace presently has no approved graph.
        draft = (active["body"]["title"] or None) if active["revision"] else None
        return {"state":"overview", "scope":scope, "focus":draft,
                **project((), active["product"], value["request"])}
    except (OSError, sqlite3.Error, ValueError):
        return {"state":"unavailable"}
