"""Marker-gated review case; never registers an agent-side approval operation."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .continuity_fixture import CASE as GUEST_CASE
    from .material_review import MaterialReview, PROTECTED, ReviewUnavailable, Work
else:
    from draft_store import DraftStore
    from continuity_fixture import CASE as GUEST_CASE
    from material_review import MaterialReview, PROTECTED, ReviewUnavailable, Work

WORK = (Work("compose-invite-rules", "earlier-invitations"),
        Work("test-invite-flow", "earlier-invitations"), Work("editor-test", None))


def _safe(root, name):
    file = Path(root) / name
    if file.is_symlink() or (file.exists() and not file.is_file()):
        raise OSError("Fixture is unavailable.")
    return file


def action(workspace, value):
    if not isinstance(value, dict):
        return {"state": "unavailable"}
    name = value.get("action")
    if name not in ("preview", "concurrent", "choose", "disable"):
        return {"state": "unavailable"}
    if value.keys() != ({"action", "preview", "answer"} if name == "choose" else {"action"}):
        return {"state": "unavailable"}
    try:
        draft_path = _safe(workspace, "material-review-fixture-draft-v1.sqlite3")
        with closing(DraftStore(draft_path)) as drafts, closing(sqlite3.connect(
                _safe(workspace, "material-review-fixture-v1.sqlite3"), isolation_level=None)) as db:
            current = drafts.initial()
            if current["revision"] == 0:
                case = GUEST_CASE
                sample = {"title":"Guest access", "active_case":case, "cases":[
                    {"id":case, "name":"Guest comments", "condition":"A guest follows an earlier invite",
                     "outcome":"Paid editors keep edit rights. Guest comments don't add a paid seat."},
                ]}
                drafts.save(current["product"], current["draft"], 0, sample)
                current = drafts.initial()
            product = current["product"]
            subject = current["body"]["active_case"]
            db.execute("CREATE TABLE IF NOT EXISTS confirmation_disabled (slot INTEGER PRIMARY KEY CHECK (slot=1))")
            disabled = db.execute("SELECT slot FROM confirmation_disabled").fetchone() is not None
            owner = object()

            def live(product_id, case_id):
                record = drafts.read(product, current["draft"])
                if record is None or product_id != product or case_id != record["body"]["active_case"]:
                    return None
                return (record["revision"], PROTECTED, True)

            gate = MaterialReview(db, owner, live, enabled=not disabled)
            if name == "preview":
                return {"state": "review", **gate.preview(product, subject, WORK)}
            if name == "concurrent":
                if disabled:
                    return {"state": "unavailable"}
                next_body = {**current["body"], "title": "Guest access, updated draft"}
                result = drafts.save(product, current["draft"], current["revision"], next_body)
                return {"state": "updated", "revision": result["revision"]}
            if name == "disable":
                db.execute("INSERT OR IGNORE INTO confirmation_disabled VALUES (1)")
                return {"state": "disabled"}
            return gate.confirm(owner, product, subject, WORK, value["preview"], value["answer"])
    except (OSError, sqlite3.Error, ReviewUnavailable, ValueError, KeyError, TypeError):
        return {"state": "unavailable"}
