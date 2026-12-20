"""Approved Linux folder staging. The path is supplied only by the native picker."""
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import uuid4

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file
    from .selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
else:
    from draft_store import DraftStore
    from evidence_api import _private_file
    from selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview


class Discovery:
    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self._choice = None

    def __call__(self, name, value):
        try:
            return self._handle(name, value)
        except (OSError, sqlite3.Error, ValueError):
            return {"state":"unavailable"}

    def _handle(self, name, value):
        if not isinstance(value, dict):
            return {"state":"unavailable"}
        path = _private_file(self.workspace, "drafts-v1.sqlite3")
        if not path.exists():
            return {"state":"unavailable"}
        with closing(DraftStore(path)) as draft:
            product = draft.initial()["product"]

        if name == "discover_preview" and value.keys() == {"path"} and isinstance(value["path"], str):
            self._choice = None
            with owner_selected(value["path"]) as (root, key):
                rows, truncated = preview(root)
            selection = uuid4().hex
            self._choice = {"selection":selection, "path":value["path"], "key":key,
                            "product":product, "rows":rows, "batch":None, "truncated":truncated}
            return {"state":"preview", "selection":selection, "folder":Path(value["path"]).name,
                    "files":[{"file":row.path,"size":row.size,"state":row.state} for row in rows],
                    "file_limit":MAX_FILE, "total_limit":MAX_TOTAL, "truncated":truncated}

        choice = self._choice
        if (choice is None or value.keys() != {"selection"} or value["selection"] != choice["selection"]
                or product != choice["product"]):
            return {"state":"unavailable"}
        with owner_selected(choice["path"]) as (root, key):
            if key != choice["key"]:
                return {"state":"unavailable"}
            dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
            if name == "discover_discard" and not dest.exists():
                self._choice = None
                return {"state":"discarded"}
            with closing(sqlite3.connect(dest)) as cx:
                stage = Staging(cx)
                if name == "discover_discard":
                    stage.discard_root(product, key)
                    self._choice = None
                    return {"state":"discarded"}
                if name == "discover_step" and not choice["truncated"]:
                    if choice["batch"] is None:
                        choice["batch"] = stage.pending(product, key, choice["rows"])
                        if choice["batch"] is None:
                            choice["batch"] = stage.begin(product, key, choice["rows"])
                    return {"state":"staging", **stage.resume(choice["batch"], product, key, root, limit=3)}
        return {"state":"unavailable"}
