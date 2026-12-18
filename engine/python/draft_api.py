"""The desktop's bounded action handler, reachable only through the private owner."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftConflict, DraftStore
else:
    from draft_store import DraftConflict, DraftStore


def action(workspace, name, value):
    db_file = Path(workspace) / "drafts-v1.sqlite3"
    if db_file.is_symlink() or (db_file.exists() and not db_file.is_file()):
        return {"state": "unavailable"}
    try:
        with closing(DraftStore(db_file)) as db:
            live = db.initial()
            if name == "read_draft" and value is None:
                return {"state": "draft", "record": live}
            if (
                name != "save_draft" or not isinstance(value, dict)
                or value.keys() != {"revision", "body"}
            ):
                return {"state": "invalid"}
            receipt = db.save(live["product"], live["draft"], value["revision"], value["body"])
            return {"state": "saved", **receipt}
    except DraftConflict as exc:
        return {"state": "conflict", "revision": exc.revision}
    except (sqlite3.Error, OSError):
        return {"state": "unavailable"}
    except (TypeError, ValueError):
        return {"state": "invalid"}
