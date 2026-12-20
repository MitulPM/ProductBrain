"""Approved Linux folder staging. The path is supplied only by the native picker."""
import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from uuid import uuid4

if __package__:
    from .draft_store import DraftStore, _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import MAX_LINES, MissingRevision, _validate
    from .selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
else:
    from draft_store import DraftStore, _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import MAX_LINES, MissingRevision, _validate
    from selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview


class Discovery:
    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self._choice = None

    def __call__(self, name, value):
        try:
            return self._handle(name, value)
        except (MissingRevision, OSError, sqlite3.Error, ValueError):
            return {"state":"unavailable"}

    def _inspect_staged(self, value):
        choice = self._choice
        if (choice is None or value.keys() != {"selection","staged","start_line","end_line"}
                or value["selection"] != choice["selection"]
                or not isinstance(value["staged"], str) or len(value["staged"]) != 32):
            return {"state":"unavailable"}
        selected = choice["staged"].get(value["staged"])
        if selected is None:
            return {"state":"unavailable"}
        a, b = value["start_line"], value["end_line"]
        if (a is not None or b is not None) and (
                type(a) is not int or type(b) is not int or not 1 <= a <= b <= MAX_LINES):
            return {"state":"invalid_locator"}
        drafts = _private_file(self.workspace, "drafts-v1.sqlite3")
        product = _existing_product(drafts)
        if product != choice["product"]:
            return {"state":"unavailable"}
        path, digest = selected
        # The token only addresses the immutable local staged snapshot. Never
        # follow or reread the original path and never open accepted evidence.
        dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
        if not dest.exists():
            return {"state":"unavailable"}
        with closing(_readonly(dest)) as db:
            row = db.execute("""SELECT CASE WHEN length(raw)<=? THEN raw ELSE NULL END
                                FROM staged_source
                                WHERE product=? AND root=? AND path=? AND digest=?""",
                             (MAX_FILE, product, choice["key"], path, digest)).fetchone()
        if row is None:
            return {"state":"unavailable"}
        raw = row[0]
        if not isinstance(raw, bytes) or sha256(raw).hexdigest() != digest:
            return {"state":"unavailable"}
        offsets = _validate(raw)
        if a is None:
            exact = raw
        elif b <= len(offsets):
            exact = raw[offsets[a - 1][0]:offsets[b - 1][1]]
        else:
            return {"state":"invalid_locator"}
        if _existing_product(drafts) != product:
            return {"state":"unavailable"}
        return {"state":"staged_passage","passage":{
            "file":path,"staged":value["staged"],"encoding":"utf-8",
            "start_line":a,"end_line":b,"lines":len(offsets),
            "bytes":base64.b64encode(exact).decode("ascii"),
        }}

    def _handle(self, name, value):
        if not isinstance(value, dict):
            return {"state":"unavailable"}
        if name == "inspect_staged_source":
            return self._inspect_staged(value)
        path = _private_file(self.workspace, "drafts-v1.sqlite3")
        if name == "discover_discard":
            choice = self._choice
            if choice is None or value.keys() != {"selection"} or value["selection"] != choice["selection"]:
                return {"state":"unavailable"}
            product = _existing_product(path)
            if product != choice["product"]:
                return {"state":"unavailable"}
            # Discard is about the stored copy, not the original folder. The
            # active picker choice supplies the captured root identity; a
            # removed or relocated original must not block local deletion.
            dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
            if dest.exists():
                with closing(sqlite3.connect(dest.absolute().as_uri() + "?mode=rw", uri=True)) as cx:
                    cx.execute("PRAGMA trusted_schema=OFF")
                    Staging(cx, initialize=False).discard_root(product, choice["key"])
            self._choice = None
            return {"state":"discarded"}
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
                            "product":product, "rows":rows, "batch":None, "truncated":truncated, "staged":{}}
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
            with closing(sqlite3.connect(dest)) as cx:
                stage = Staging(cx)
                if name == "discover_step" and not choice["truncated"]:
                    if choice["batch"] is None:
                        choice["batch"] = stage.pending(product, key, choice["rows"])
                        if choice["batch"] is None:
                            choice["batch"] = stage.begin(product, key, choice["rows"])
                    result = stage.resume(choice["batch"], product, key, root, limit=3, identify_staged=True)
                    for row in result["files"]:
                        digest = row.pop("_digest", None)
                        if digest is not None:
                            token = uuid4().hex
                            choice["staged"][token] = (row["file"], digest)
                            row["staged"] = token
                    return {"state":"staging", **result}
        return {"state":"unavailable"}
