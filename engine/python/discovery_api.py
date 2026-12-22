"""Approved Linux folder staging. The path is supplied only by the native picker."""
import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from uuid import uuid4
from time import monotonic
from datetime import datetime, timezone, timedelta
from math import ceil

if __package__:
    from .draft_store import DraftStore, _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import DamagedRevision, EvidenceStore, MAX_LINES, MissingRevision, _validate
    from .selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
    from .selected_file_watch import SelectedFileWatch, WatchGrant, WatchTarget, selection_digest, stage_local_evidence
else:
    from draft_store import DraftStore, _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import DamagedRevision, EvidenceStore, MAX_LINES, MissingRevision, _validate
    from selected_files import MAX_FILE, MAX_TOTAL, Staging, owner_selected, preview
    from selected_file_watch import SelectedFileWatch, WatchGrant, WatchTarget, selection_digest, stage_local_evidence


class Discovery:
    def __init__(self, workspace):
        self.workspace = Path(workspace)
        self._choice = None
        self._eligible = None
        self._grant = None
        self._watch = None
        self._connector_state = "unselected"
        self._revoked_selection = None
        self._session = uuid4().hex
        self._fetch_attempts = 0
        self._expires_utc = None
        self._last_success_utc = None

    @staticmethod
    def _utc(value):
        return value.isoformat(timespec="seconds").replace("+00:00","Z")

    def _connector_status(self):
        state=self._connector_state
        result={"state":state,"fetch_attempts":self._fetch_attempts,
                "health":"checked_local" if state in {"active","queued"} and self._last_success_utc else "not_current",
                "expires_at_utc":self._expires_utc,"last_success_utc":self._last_success_utc}
        if self._eligible and state in {"eligible","active","queued"}:
            result["source"]=self._eligible["target"].selected.path
            result["selection"]=self._eligible["selection"]
        if state in {"active","queued"} and self._grant:
            result["remaining_ms"]=max(0,ceil((self._grant.expires_at-monotonic())*1000))
        return result

    def _stop_connector(self,state="revoked"):
        self._grant=None
        if self._watch is not None:
            self._fetch_attempts=self._watch.fetch_attempts
            self._watch.disable()
            self._watch=None
        self._revoked_selection=self._eligible["selection"] if self._eligible else None
        self._eligible=None
        self._connector_state=state
        if state=="unselected":
            self._expires_utc=None
            self._last_success_utc=None

    def _local_connector(self,name,value):
        eligible=self._eligible
        if eligible:
            try:
                valid=_existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))==eligible["product"]
            except (MissingRevision,OSError,sqlite3.Error,ValueError):
                valid=False
            if not valid or self._grant and monotonic()>=self._grant.expires_at:
                self._stop_connector("expired")
                eligible=None
        if name=="read_local_connector":
            if value!={}:return {"state":"unavailable"}
        elif eligible is None:
            if (name=="run_local_connector" and self._connector_state in {"revoked","expired"}
                and self._revoked_selection is not None and value=={"selection":self._revoked_selection}):
                return self._connector_status()
            return {"state":"unavailable"}
        elif name=="authorize_local_connector":
            if (set(value) not in ({"selection","choice"},{"selection","choice","duration_seconds"})
                    or value.get("selection")!=eligible["selection"] or value.get("choice")!="authorize_one_local_source"
                    or type(value.get("duration_seconds",600)) is not int or value.get("duration_seconds",600) not in (60,600)):
                return {"state":"unavailable"}
        elif value!={"selection":eligible["selection"]}:
            return {"state":"unavailable"}
        if name=="revoke_local_connector":
            self._stop_connector()
        elif name=="authorize_local_connector":
            if self._connector_state!="eligible" or eligible is None:
                return {"state":"unavailable"}
            target=eligible["target"]
            duration=value.get("duration_seconds",600)
            grant=WatchGrant(self._session,eligible["product"],uuid4().hex,1,
                selection_digest((target,)),eligible["key"],monotonic()+duration)
            self._expires_utc=self._utc(datetime.now(timezone.utc)+timedelta(seconds=duration))
            self._last_success_utc=None
            self._grant=grant
            def stage(observation,raw,allowed):
                if (not allowed() or self._eligible is not eligible or
                    _existing_product(_private_file(self.workspace,"drafts-v1.sqlite3"))!=eligible["product"]):
                    return None
                with closing(sqlite3.connect(_private_file(self.workspace,"evidence-v1.sqlite3"),isolation_level=None)) as db:
                    db.execute("PRAGMA trusted_schema=OFF")
                    return stage_local_evidence(EvidenceStore(db),observation,raw,allowed)
            try:
                self._watch=SelectedFileWatch(eligible["root"],(target,),grant,lambda:self._grant,stage,coalesce=0)
            except (OSError,ValueError):
                self._stop_connector("expired" if monotonic()>=grant.expires_at else "unavailable")
            else:
                self._connector_state="active"
                self._fetch_attempts=0
                self._last_success_utc=self._utc(datetime.now(timezone.utc))
        elif name=="queue_local_connector":
            if self._connector_state!="active" or self._watch is None or eligible is None:
                return {"state":"unavailable"}
            if self._watch.notify(eligible["target"].source_id):
                self._connector_state="queued"
            else:self._stop_connector("expired" if monotonic()>=self._grant.expires_at else "unavailable")
        elif name=="run_local_connector":
            if self._connector_state=="queued" and self._watch is not None:
                result=self._watch.tick()
                self._fetch_attempts=self._watch.fetch_attempts
                if result.state=="checked":
                    if monotonic()>=self._grant.expires_at:self._stop_connector("expired")
                    else:
                        self._connector_state="active"
                        self._last_success_utc=self._utc(datetime.now(timezone.utc))
                else:self._stop_connector("expired" if monotonic()>=self._grant.expires_at else "unavailable")
            elif self._connector_state not in {"expired","revoked"}:
                return {"state":"unavailable"}
        elif name!="read_local_connector":
            return {"state":"unavailable"}
        # A status response can arrive just as the real grant expires.
        if self._grant is not None and monotonic()>=self._grant.expires_at:
            self._stop_connector("expired")
        return self._connector_status()

    def __call__(self, name, value):
        try:
            return self._handle(name, value)
        except (DamagedRevision, MissingRevision, OSError, sqlite3.Error, ValueError):
            return {"state":"unavailable"}

    def _snapshot(self, selection, staged):
        choice = self._choice
        if (choice is None or selection != choice["selection"]
                or not isinstance(staged,str) or len(staged)!=32):
            raise MissingRevision("Select an exact staged snapshot.")
        selected = choice["staged"].get(staged)
        if selected is None:
            raise MissingRevision("The snapshot is outside the selection.")
        drafts = _private_file(self.workspace, "drafts-v1.sqlite3")
        product = _existing_product(drafts)
        if product != choice["product"]:
            raise MissingRevision("The selected product changed.")
        path, digest = selected
        # The token only addresses the immutable local staged snapshot. Never
        # follow or reread the original path and never open accepted evidence.
        dest = _private_file(self.workspace, "discovery-staging-v1.sqlite3")
        if not dest.exists():
            raise MissingRevision("The snapshot is no longer staged.")
        with closing(_readonly(dest)) as db:
            row = db.execute("""SELECT CASE WHEN length(raw)<=? THEN raw ELSE NULL END, flagged
                                FROM staged_source
                                WHERE product=? AND root=? AND path=? AND digest=?""",
                             (MAX_FILE, product, choice["key"], path, digest)).fetchone()
        if row is None:
            raise MissingRevision("The exact snapshot is no longer staged.")
        raw, flagged = row
        if not isinstance(raw, bytes) or sha256(raw).hexdigest() != digest:
            raise DamagedRevision("The staged bytes changed.")
        offsets = _validate(raw)
        if _existing_product(drafts) != product or choice is not self._choice:
            raise MissingRevision("The selected product or root changed.")
        return choice, path, raw, offsets, flagged

    def _inspect_staged(self, value):
        if value.keys() != {"selection","staged","start_line","end_line"}:
            return {"state":"unavailable"}
        choice, path, raw, offsets, flagged = self._snapshot(value["selection"],value["staged"])
        a, b = value["start_line"], value["end_line"]
        if (a is not None or b is not None) and (
                type(a) is not int or type(b) is not int or not 1 <= a <= b <= MAX_LINES):
            return {"state":"invalid_locator"}
        if a is None:
            exact = raw
        elif b <= len(offsets):
            exact = raw[offsets[a - 1][0]:offsets[b - 1][1]]
        else:
            return {"state":"invalid_locator"}
        if a is None and raw and flagged==0:
            choice["reviewed"].add(value["staged"])
        return {"state":"staged_passage","can_retain":a is None and bool(raw) and flagged==0,"passage":{
            "file":path,"staged":value["staged"],"encoding":"utf-8",
            "start_line":a,"end_line":b,"lines":len(offsets),
            "bytes":base64.b64encode(exact).decode("ascii"),
        }}

    def _retain_staged(self,value):
        if (value.keys()!={"selection","staged","choice"} or value["choice"]!="keep_as_evidence"
                or not isinstance(value["staged"],str)):
            return {"state":"unavailable"}
        choice,path,raw,_,flagged=self._snapshot(value["selection"],value["staged"])
        if value["staged"] not in choice["reviewed"] or flagged!=0 or not raw:
            return {"state":"unavailable"}
        # Distinguish same-named files from different selected roots and
        # relative paths; never send the private origin to the renderer.
        origin=sha256((choice["key"]+"\0"+path).encode("utf-8")).hexdigest()
        dest=_private_file(self.workspace,"evidence-v1.sqlite3")
        with closing(sqlite3.connect(dest,isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            store=EvidenceStore(db)
            reference=store.retain_selected_snapshot(choice["product"],origin,Path(path).name,raw)
            source=store.passage(choice["product"],reference)["source_id"]
        # Keeping evidence grants no future read. Expose only this exact
        # retained selection for a separate explicit session grant in Settings.
        self._stop_connector("unselected")
        matches=[row for row in choice["rows"] if row.path==path and row.state=="selected"]
        if len(matches)==1:
            self._eligible={"selection":uuid4().hex,"root":choice["path"],"key":choice["key"],"product":choice["product"],
                "target":WatchTarget(source,matches[0],reference,sha256(raw).hexdigest(),())}
            self._connector_state="eligible"
        return {"state":"retained_evidence","reference":reference}

    def _handle(self, name, value):
        if not isinstance(value, dict):
            return {"state":"unavailable"}
        if name in {"read_local_connector","authorize_local_connector","queue_local_connector","run_local_connector","revoke_local_connector"}:
            return self._local_connector(name,value)
        if name == "inspect_staged_source":
            return self._inspect_staged(value)
        if name == "retain_staged_source":
            return self._retain_staged(value)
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
            self._stop_connector("unselected")
            return {"state":"discarded"}
        if not path.exists():
            return {"state":"unavailable"}
        with closing(DraftStore(path)) as draft:
            product = draft.initial()["product"]

        if name == "discover_preview" and value.keys() == {"path"} and isinstance(value["path"], str):
            self._stop_connector("unselected")
            self._choice = None
            with owner_selected(value["path"]) as (root, key):
                rows, truncated = preview(root)
            selection = uuid4().hex
            self._choice = {"selection":selection, "path":value["path"], "key":key,
                            "product":product, "rows":rows, "batch":None, "truncated":truncated,
                            "staged":{},"reviewed":set()}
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
