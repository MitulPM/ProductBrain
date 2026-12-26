"""Explicit private new-profile import; no historical authority is revived.

Existing draft/evidence schemas are reused. Publication is one catalog rename;
historical records live outside the active workspace in its private envelope.
"""
import base64
import ctypes
import fcntl
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import tempfile
import unicodedata
from datetime import datetime

if __package__:
    from .legacy_archive import _read_sealed, _inspect_raw, _json, _signature, _no_sidecars
    from .draft_store import DraftStore
    from .discovery_api import grant_clock
    from .evidence_store import EvidenceStore, _validate
else:
    from legacy_archive import _read_sealed, _inspect_raw, _json, _signature, _no_sidecars
    from draft_store import DraftStore
    from discovery_api import grant_clock
    from evidence_store import EvidenceStore, _validate

OPERATIONS=frozenset({"select_historical_import","publish_historical_import","close_historical_import","read_historical_import_source","read_imported_history"})
UNAVAILABLE={"state":"unavailable"}
LIMIT=50
HEX=re.compile(r"[a-f0-9]{32}\Z")
# This is a conservative admission check for visible common credential forms,
# not a general secret detector. Unknown formats and structures are rejected.
SECRET=re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})|[\"'](?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|client[_-]?secret|credential)[\"']\s*:\s*[\"'][^\"']+",re.I)


def _encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def _safe_text(value, limit=512):
    return isinstance(value,str) and 0<len(value.encode())<=limit and not any(unicodedata.category(c)=="Cc" for c in value)


def _keys(value,keys):
    if type(value) is not dict or set(value)!=set(keys.split()):
        raise ValueError("Unexpected historical export fields.")
    return value


def _lab(raw):
    data=_json(raw.decode("utf-8"))
    _keys(data,"format schemaVersion draft")
    if data["format"]!="productbrain.decision-lab" or data["schemaVersion"]!=11:
        raise ValueError("Unsupported Lab export.")
    draft=_keys(data["draft"],"change cases")
    if not _safe_text(draft["change"]) or type(draft["cases"]) is not list or not 1<=len(draft["cases"])<=2:
        raise ValueError("Expected exact historical Lab draft export.")
    rows=[];seen=set()
    for case in draft["cases"]:
        _keys(case,"id actor condition action outcome basis protection comparison question control trials decisionNote timeline receipt citation laterSource")
        # Only the pinned historical exporter shape is supported. General Lab
        # decision drafts/approval objects are not implicitly converted.
        if not _safe_text(case["id"]) or case["id"] in seen or any(case[k]!="" for k in ("actor","condition","action","outcome")):
            raise ValueError("Unexpected Lab decision content.")
        seen.add(case["id"])
        if (case["protection"]!={"keep":"","prevent":""} or case["comparison"]!={"claims":[{"scope":"","claim":"","basis":""}]*2,"relation":"","overlap":"","incompatible":False}
            or case["question"]!={"text":"","answers":["",""],"choice":""} or case["control"] is not False or case["trials"]!=["",""]
            or case["decisionNote"]!={"chosen":"","reason":"","rejected":"","reconsider":""} or case["receipt"]!={"recipient":"","date":"","reference":""} or case["laterSource"] is not None):
            raise ValueError("Unrecognized Lab policy or receipt fields.")
        basis=_keys(case["basis"],"kind note")
        if basis["kind"]!="" or not isinstance(basis["note"],str) or len(basis["note"].encode())>8192:
            raise ValueError("Invalid historical note.")
        timeline=_keys(case["timeline"],"document effective received source")
        if any(timeline[k]!="" for k in ("document","effective","received")):raise ValueError("Unsupported temporal fields.")
        source=_keys(timeline["source"],"id title bytes recordedAt")
        citation=_keys(case["citation"],"sourceId start end digest")
        if not all(_safe_text(source[k]) for k in ("id","title","recordedAt")) or source["id"] in seen:
            raise ValueError("Invalid or duplicate historical source.")
        seen.add(source["id"])
        if datetime.fromisoformat(source["recordedAt"].replace("Z","+00:00")).tzinfo is None:raise ValueError("Ambiguous source time.")
        content=base64.b64decode(source["bytes"],validate=True)
        text=content.decode("utf-8");_validate(content)
        count=sum(bool(line) for line in re.findall(r"[^\r\n\u0085\u2028\u2029]*(?:\r\n|[\r\n\u0085\u2028\u2029]|$)",text))
        if (not 0<len(content)<=8192 or citation["sourceId"]!=source["id"] or type(citation["start"]) is not int or type(citation["end"]) is not int
                or citation["start"]!=1 or citation["end"]!=count or citation["digest"]!=sha256(content).hexdigest() or SECRET.search(content)):
            raise ValueError("Historical Lab source or locator did not match.")
        rows.append({"reference":source["id"],"source_id":source["id"],"recorded_at":source["recordedAt"],
                     "title":source["title"],"content":content,"historical_case":case["id"],"citation":citation,
                     "provenance":"Lab export source identity; basis note is unverified","unsupported":sorted(set(case)-{"timeline","citation","id"})})
    return {"format":"decision-lab-v11","rows":rows,"receipts":[],"unsupported":"Original Lab draft fields remain historical; no decisions or receipts are adopted."}


def inspect_import(path):
    raw,sig=_read_sealed(path,with_signature=True,sqlite_only=False)
    if SECRET.search(raw):raise ValueError("Archive contains a recognizable credential.")
    if raw.startswith(b"SQLite format 3\0"):
        archive=_inspect_raw(raw);rows=[]
        for original in archive["sources"]:
            payload=_json(original["payload_json"])
            content=original["text"].encode();_validate(content)
            title=payload.get("title")
            if not _safe_text(title) or not _safe_text(original["source_id"]) or not _safe_text(original["recorded_at"]) or len(content)>128*1024 or SECRET.search(content):raise ValueError("Unsupported historical source title or contents.")
            rows.append({"reference":original["reference"],"source_id":original["source_id"],"recorded_at":original["recorded_at"],
                         "title":title,"content":content,"source_date":payload.get("date"),"payload_sha256":sha256(original["payload_json"].encode()).hexdigest(),
                         "provenance":"Released archive version fingerprint","unsupported":sorted(set(payload)-{"id","text","title","date"})})
        receipts=[{k:v for k,v in r.items() if k!="receipt_json"}|{"receipt_sha256":sha256(r["receipt_json"].encode()).hexdigest()} for r in archive["historical_receipts"]]
        data={"format":archive["format"],"rows":rows,"receipts":receipts,
              "unsupported":"Historical receipts, graph, source metadata and native-v2 knowledge stay in the sealed original; no authority is imported."}
    else:data=_lab(raw)
    if not 1<=len(data["rows"])<=LIMIT or len(data["receipts"])>LIMIT or len({r["reference"] for r in data["rows"]})!=len(data["rows"]):
        raise ValueError("Archive exceeds the exact supported import scope.")
    return raw,sig,data


def _identity(path, private=True):
    path=Path(path)
    if path.resolve(strict=True)!=path:raise ValueError("Moved or linked private folder.")
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or (stat.S_IMODE(info.st_mode)!=0o700 if private else info.st_mode&0o022):
        raise ValueError("Untrusted catalog directory.")
    return f"{info.st_dev:x}:{info.st_ino:x}"


def _data_root(workspace):
    ws=Path(workspace).resolve(strict=True);_identity(ws)
    if ws.name!="workspace-v1":raise ValueError("Unknown workspace.")
    if ws.parent.name=="org.productbrain.desktop":data=ws.parent
    elif HEX.fullmatch(ws.parent.name) and ws.parent.parent.name=="profiles-v1":
        _identity(ws.parent);_identity(ws.parent.parent);data=ws.parent.parent.parent
        if data.name!="org.productbrain.desktop":raise ValueError("Unknown managed profile.")
    else:raise ValueError("Unknown workspace.")
    _identity(data,False)
    return data


def _write(path,raw,mode=0o600):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as file:file.write(raw);file.flush();os.fsync(file.fileno())


def _sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def _read_private(path,limit=32*1024*1024,*,mode=None,signature=False,sqlite=False):
    # Descriptor-anchored read, never let SQLite reopen a user-modifiable path.
    path=Path(path)
    if not path.is_absolute() or ".." in path.parts or not path.name:raise ValueError("Invalid private file path.")
    flags=os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW
    directory=os.open(path.anchor,flags|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            new=os.open(part,flags|os.O_DIRECTORY,dir_fd=directory);os.close(directory);directory=new
        if sqlite:_no_sidecars(directory,path.name)
        fd=os.open(path.name,flags|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,"rb") as file:
            info=os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1
                or stat.S_IMODE(info.st_mode) not in ((mode,) if mode is not None else (0o400,0o600)) or not 0<info.st_size<=limit):
                raise ValueError("Untrusted historical file.")
            raw=file.read(limit+1);after=os.fstat(file.fileno())
            if len(raw)!=info.st_size or _signature(after)!=_signature(info) or _signature(os.stat(path.name,dir_fd=directory,follow_symlinks=False))!=_signature(info):
                raise ValueError("Historical file changed.")
            if sqlite:
                _no_sidecars(directory,path.name)
                if raw[:16]!=b"SQLite format 3\0" or raw[18:20]!=b"\x01\x01":raise ValueError("Active history snapshot is not a sealed rollback database.")
        return (raw,_signature(info)) if signature else raw
    finally:os.close(directory)


@contextmanager
def _memory_snapshot(raw):
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(raw)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        budget=2000;deadline=grant_clock()+5
        def progress():
            nonlocal budget
            budget-=1
            return budget<=0 or grant_clock()>=deadline
        db.set_progress_handler(progress,1000)
        yield db


@contextmanager
def _catalog(data):
    root=data/"profiles-v1";root.mkdir(mode=0o700,exist_ok=True)
    identity=_identity(root)
    path=root/".profile-catalog.writer";fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:raise ValueError("Untrusted catalog lock.")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield root,identity
    finally:os.close(fd)


def _names(root,stage=None):
    names={"default workspace"};entries=[p for p in root.iterdir() if p!=stage]
    if len(entries)>33:raise ValueError("Profile catalog limit.")
    for item in entries:
        if item.name==".profile-catalog.writer":continue
        if not HEX.fullmatch(item.name):raise ValueError("Catalog contains unavailable entries.")
        _identity(item)
        entry=_keys(json.loads(_read_private(item/"profile.json",4096,mode=0o600)),"version id label workspace")
        ws=item/"workspace-v1"
        if entry["version"]!=1 or entry["id"]!=item.name or entry["workspace"]!=_identity(ws) or not _safe_text(entry["label"],80):
            raise ValueError("Unverified profile registration.")
        if os.path.lexists(item/"product.json"):
            bound=_keys(json.loads(_read_private(item/"product.json",4096,mode=0o600)),"product draft")
            if not all(isinstance(v,str) and HEX.fullmatch(v) for v in bound.values()):raise ValueError("Invalid profile binding.")
            info=(ws/"drafts-v1.sqlite3").lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o022:raise ValueError("Invalid managed draft.")
        elif any(ws.iterdir()):raise ValueError("Unbound profile.")
        key=entry["label"].casefold()
        if key in names:raise ValueError("Duplicate catalog label.")
        names.add(key)
    if len(names)>32:raise ValueError("Profile catalog full.")
    return names


def _publish(root,stage,target,identity,stage_identity):
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if f"{info.st_dev:x}:{info.st_ino:x}"!=identity:raise ValueError("Catalog moved before publication.")
        stage_info=os.stat(stage.name,dir_fd=fd,follow_symlinks=False)
        if f"{stage_info.st_dev:x}:{stage_info.st_ino:x}"!=stage_identity or not stat.S_ISDIR(stage_info.st_mode):raise ValueError("Staged profile moved.")
        rename=ctypes.CDLL(None,use_errno=True).renameat2
        rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint);rename.restype=ctypes.c_int
        if rename(fd,os.fsencode(stage.name),fd,os.fsencode(target.name),1):raise OSError(ctypes.get_errno(),"Profile publication failed.")
        os.fsync(fd)
    finally:os.close(fd)


def publish(workspace,source,expected,label,*,fault=lambda phase:None,owner_guard=lambda:None):
    workspace=Path(workspace);data_root=_data_root(workspace);owner_identity=_identity(workspace.resolve(strict=True));owner_guard()
    if not _safe_text(label,80) or label.strip()!=label or source==data_root or data_root in source.parents:raise ValueError("Invalid private import scope.")
    raw,sig,data=inspect_import(source)
    if (sha256(raw).hexdigest(),sig)!=expected:raise ValueError("Selected archive changed.")
    with _catalog(data_root) as (root,identity):
        names=_names(root)
        if label.casefold() in names:raise ValueError("Profile label already used.")
        identifier=secrets.token_hex(16);target=root/identifier
        with tempfile.TemporaryDirectory(prefix=".pb-new-profile-",dir=root) as folder:
            stage=Path(folder);stage_identity=_identity(stage);ws=stage/"workspace-v1";ws.mkdir(mode=0o700)
            historical=stage/"historical-not-authority";historical.mkdir(mode=0o700)
            draft_path=ws/"drafts-v1.sqlite3";evidence_path=ws/"evidence-v1.sqlite3"
            with closing(DraftStore(draft_path)) as drafts:
                blank=drafts.initial();product=blank["product"];draft=blank["draft"]
                body=blank["body"];body["title"]="Review imported historical sources"
                body["cases"][0]["name"]="Review imported source evidence"
                receipt=drafts.save(product,draft,0,body)
                if drafts.read(product,draft)["body"]!=body:raise ValueError("Staged draft verification failed.")
            draft_path.chmod(0o600);fault("draft")
            manifest={"version":1,"format":data["format"],"archive_sha256":expected[0],"product":product,"draft":draft,
                      "current_authority":"none","unsupported":data["unsupported"],"historical_receipts":data["receipts"],"sources":[]}
            with closing(sqlite3.connect(evidence_path,isolation_level=None)) as db:
                store=EvidenceStore(db)
                for row in data["rows"]:
                    content=row["content"];digest=sha256(content).hexdigest()
                    # Each exact legacy revision is a separately retained source.
                    # No inferred source-head relationship or historical approval.
                    origin=sha256(_encode([expected[0],row["reference"]])).hexdigest()
                    caption=row["title"].replace("/","／").replace("\\","＼")
                    if len(caption.encode())>512:raise ValueError("Unsupported source display name.")
                    ref=store.retain_selected_snapshot(product,origin,caption,content)
                    passage=store.passage(product,ref)
                    if passage["raw"]!=content or passage["content_sha"]!=digest:raise ValueError("Staged evidence verification failed.")
                    manifest["sources"].append({k:v for k,v in row.items() if k!="content"}|{"current_reference":ref,"current_source_id":passage["source_id"],"content_sha256":digest})
                    fault("source")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("Staged evidence damaged.")
            evidence_path.chmod(0o600)
            _write(historical/"original.archive",raw,0o400);_write(historical/"manifest.json",_encode(manifest),0o400)
            _write(stage/"product.json",_encode({"product":product,"draft":draft}))
            _write(stage/"profile.json",_encode({"version":1,"id":identifier,"label":label,"workspace":_identity(ws)}))
            # Verify the exact ordinary readers and physical inventory before
            # publishing. There are deliberately no current authority journals.
            if set(p.name for p in ws.iterdir())!={"drafts-v1.sqlite3","evidence-v1.sqlite3"}:raise ValueError("Unexpected staged authority or data.")
            with closing(sqlite3.connect(draft_path)) as db:
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("Staged draft damaged.")
            for p in (draft_path,evidence_path,historical,ws,stage):_sync(p)
            if _read_private(historical/"original.archive")!=raw or json.loads(_read_private(historical/"manifest.json"))!=manifest:raise ValueError("Historical preservation failed.")
            fault("before_publish")
            check,again= _read_sealed(source,with_signature=True,sqlite_only=False)
            owner_guard()
            if (sha256(check).hexdigest()!=expected[0] or again!=expected[1] or _identity(root)!=identity
                or _identity(workspace.resolve(strict=True))!=owner_identity or _data_root(workspace)!=data_root or _names(root,stage)!=names):raise ValueError("Archive, current workspace or catalog changed.")
            _publish(root,stage,target,identity,stage_identity)
            fault("after_publish")
        return {"state":"historical_imported","profile":{"id":identifier,"label":label},"archive_sha256":expected[0],"current_authority":"none"}


def _row_summary(row):
    return {k:v for k,v in row.items() if k!="content"}|{"content_sha256":sha256(row["content"]).hexdigest()}


class HistoricalImportOwner:
    def __init__(self,workspace):
        self.source=Path(workspace)
        self.workspace=self.source.resolve(strict=True)
        self.workspace_identity=_identity(self.workspace)
        self.pending=None

    def _still_current(self):
        if self.source.resolve(strict=True)!=self.workspace or _identity(self.workspace)!=self.workspace_identity:
            raise ValueError("The authenticated workspace moved.")

    def __call__(self,name,value):
        try:
            self._still_current()
            if name=="read_imported_history":
                return self.read_history(value)
            if name=="select_historical_import":
                self.pending=None
                if value is None:return {"state":"cancelled"}
                if type(value) is not dict or set(value)!={"path"} or not isinstance(value["path"],str):return UNAVAILABLE.copy()
                source=Path(value["path"]);data_root=_data_root(self.workspace)
                if not source.is_absolute() or source==data_root or data_root in source.parents:raise ValueError("Archive overlaps product data.")
                raw,sig,data=inspect_import(source)
                token=secrets.token_hex(16);digest=sha256(raw).hexdigest()
                reply={"state":"historical_import_review","selection":token,"format":data["format"],"archive_sha256":digest,
                       "sources":[_row_summary(r) for r in data["rows"]],"historical_receipts":data["receipts"],
                       "unsupported":data["unsupported"],"current_authority":"none"}
                if len(json.dumps(reply,ensure_ascii=True).encode())>80_000:raise ValueError("Archive review exceeds the supported response.")
                self.pending=(token,source,(digest,sig),grant_clock()+600)
                return reply
            if name=="read_historical_import_source":
                if not self.pending or type(value) is not dict or set(value)!={"selection","index"}:return UNAVAILABLE.copy()
                token,source,expected,expiry=self.pending
                if value["selection"]!=token or type(value["index"]) is not int or not 0<=value["index"]<LIMIT or grant_clock()>=expiry:return UNAVAILABLE.copy()
                raw,sig,data=inspect_import(source)
                if (sha256(raw).hexdigest(),sig)!=expected:raise ValueError("Selected archive changed.")
                if value["index"]>=len(data["rows"]):return UNAVAILABLE.copy()
                row=data["rows"][value["index"]];self._still_current()
                if grant_clock()>=expiry:raise ValueError("Historical review expired before source read.")
                return {"state":"historical_import_source","selection":token,"index":value["index"],"reference":row["reference"],
                        "content_sha256":sha256(row["content"]).hexdigest(),"bytes":base64.b64encode(row["content"]).decode("ascii")}
            if name=="close_historical_import":
                if self.pending and value=={"selection":self.pending[0]}:
                    self.pending=None;return {"state":"closed"}
                return UNAVAILABLE.copy()
            if name!="publish_historical_import" or not self.pending or type(value) is not dict or set(value)!={"selection","archive_sha256","label","confirmed"}:return UNAVAILABLE.copy()
            token,source,expected,expiry=self.pending
            if value["selection"]!=token or value["archive_sha256"]!=expected[0] or value["confirmed"] is not True or grant_clock()>=expiry:return UNAVAILABLE.copy()
            # The ticket is one-use even when disk/publish/verification fails.
            self.pending=None
            def guard():
                self._still_current()
                if grant_clock()>=expiry:raise ValueError("Historical import review expired before publication.")
            return publish(self.workspace,source,expected,value["label"],owner_guard=guard)
        except (OSError,ValueError,LookupError,TypeError,UnicodeError,RecursionError,sqlite3.Error):
            if name!="read_imported_history":self.pending=None
            return UNAVAILABLE.copy()

    def read_history(self,value):
        if value is not None:return UNAVAILABLE.copy()
        ws=self.workspace
        if not HEX.fullmatch(ws.parent.name) or ws.parent.parent.name!="profiles-v1":return {"state":"no_imported_history"}
        _data_root(ws);history=ws.parent/"historical-not-authority"
        if not os.path.lexists(history):return {"state":"no_imported_history"}
        _identity(history)
        raw,sig,data=inspect_import(history/"original.archive")
        manifest_snapshot=_read_private(history/"manifest.json",256*1024,mode=0o400,signature=True)
        binding_snapshot=_read_private(ws.parent/"product.json",4096,mode=0o600,signature=True)
        manifest=json.loads(manifest_snapshot[0])
        binding=_keys(json.loads(binding_snapshot[0]),"product draft")
        if (type(manifest) is not dict or set(manifest)!={"version","format","archive_sha256","product","draft","current_authority","unsupported","historical_receipts","sources"}
            or manifest["version"]!=1 or manifest["format"]!=data["format"] or manifest["archive_sha256"]!=sha256(raw).hexdigest()
            or manifest["current_authority"]!="none" or manifest["unsupported"]!=data["unsupported"] or manifest["historical_receipts"]!=data["receipts"]
            or {k:manifest[k] for k in ("product","draft")}!=binding or type(manifest["sources"]) is not list or len(manifest["sources"])!=len(data["rows"])):
            raise ValueError("Historical import manifest changed.")
        draft_path=ws/"drafts-v1.sqlite3";evidence_path=ws/"evidence-v1.sqlite3"
        draft_snapshot=_read_private(draft_path,mode=0o600,signature=True,sqlite=True)
        evidence_snapshot=_read_private(evidence_path,mode=0o600,signature=True,sqlite=True)
        with _memory_snapshot(draft_snapshot[0]) as db:
            if db.execute("SELECT product,draft FROM draft_workspace WHERE slot=1").fetchall()!=[(binding["product"],binding["draft"])]:raise ValueError("Current historical draft binding changed.")
        if __package__:
            from .evidence_store import EvidenceReader
        else:
            from evidence_store import EvidenceReader
        # In-memory validated snapshots cannot follow an external symlink,
        # create a sidecar, or change active evidence on history read.
        with _memory_snapshot(evidence_snapshot[0]) as db:
            reader=EvidenceReader(db)
            for original,mapped in zip(data["rows"],manifest["sources"]):
                if type(mapped) is not dict:raise ValueError("Invalid historical mapping.")
                expected=_row_summary(original);reference=mapped.get("current_reference")
                if not isinstance(reference,str) or not re.fullmatch(r"[a-f0-9]{32}#text",reference):raise ValueError("Invalid current historical locator.")
                if {k:v for k,v in mapped.items() if k not in {"current_reference","current_source_id"}}!=expected:raise ValueError("Historical source mapping changed.")
                origin=sha256(_encode([manifest["archive_sha256"],original["reference"]])).hexdigest()
                matches=db.execute("SELECT revision FROM retained_discovery_evidence WHERE product=? AND origin=? AND content_sha=?",(binding["product"],origin,expected["content_sha256"])).fetchall()
                passage=reader.passage(binding["product"],reference)
                if matches!=[(reference.removesuffix("#text"),)] or passage["raw"]!=original["content"] or passage["source_id"]!=mapped.get("current_source_id"):
                    raise ValueError("Current historical evidence mapping changed.")
        if (_read_private(draft_path,mode=0o600,signature=True,sqlite=True)!=draft_snapshot
                or _read_private(evidence_path,mode=0o600,signature=True,sqlite=True)!=evidence_snapshot
                or _read_private(history/"manifest.json",256*1024,mode=0o400,signature=True)!=manifest_snapshot
                or _read_private(ws.parent/"product.json",4096,mode=0o600,signature=True)!=binding_snapshot):
            raise ValueError("Historical active or archive binding changed during read.")
        raw_after,sig_after=_read_sealed(history/"original.archive",with_signature=True,sqlite_only=False)
        if raw_after!=raw or sig_after!=sig:raise ValueError("Historical archive changed during read.")
        reply={"state":"imported_history","format":manifest["format"],"archive_sha256":manifest["archive_sha256"],"product":binding["product"],
               "sources":manifest["sources"],"historical_receipts":manifest["historical_receipts"],"unsupported":manifest["unsupported"],"current_authority":"none"}
        self._still_current()
        return reply if len(json.dumps(reply,ensure_ascii=True).encode())<=80_000 else UNAVAILABLE.copy()
