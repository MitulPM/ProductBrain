"""Offline Linux recovery of a bounded native workspace subset.

No current workspace promotion: recovered approvals remain historical bytes.
The source or backup lock and an atomic no-replace directory publication
prevent a competing restore or ordinary writer from seeing partial files.
"""
from contextlib import closing
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile

if __package__:
    from .workspace_lock import own_workspace, WorkspaceBusy
    from .draft_store import SCHEMA
    from .evidence_store import EvidenceStore
    from .evidence_provenance import Provenance
    from .ordinary_evidence_lineage import _META as LINEAGE_PINS, _ASSERTIONS as LINEAGE_ASSERTIONS
    from .product_statement_owner import FILE as STATEMENT_FILE, _validate_schema as validate_statement_schema
else:
    from workspace_lock import own_workspace, WorkspaceBusy
    from draft_store import SCHEMA
    from evidence_store import EvidenceStore
    from evidence_provenance import Provenance
    from ordinary_evidence_lineage import _META as LINEAGE_PINS, _ASSERTIONS as LINEAGE_ASSERTIONS
    from product_statement_owner import FILE as STATEMENT_FILE, _validate_schema as validate_statement_schema

ACTIVE=("drafts-v1.sqlite3","evidence-v1.sqlite3")
HISTORICAL=("local-approvals-v1.sqlite3","reviewed-checks-v1.sqlite3",
            "local-build-verification-v1.sqlite3","correction-attention-v1.sqlite3",
            "owner-pasted-proposals-v1.sqlite3", STATEMENT_FILE)
MANIFEST="recovery-manifest.json"
MANIFEST_FORMAT=1
LIMIT=128*1024*1024


def _private(path,directory=False,*,cold_source=False):
    path=Path(path)
    if not path.is_absolute() or path.resolve(strict=True)!=path:
        raise ValueError("Expected an exact absolute owner path without symlinks.")
    info=path.lstat()
    mode=stat.S_IMODE(info.st_mode)
    # Ordinary SQLite creates 0644 with a normal umask, inside its
    # owner-only 0700 workspace. Such a file is readable only after
    # traversing that private, locked root. Do not chmod the original.
    # This exception never applies to a sealed backup or recovered file.
    allowed=(0o400,0o600,0o644) if cold_source else (0o400,0o600)
    if cold_source:
        if directory or path.name not in ACTIVE+HISTORICAL:
            raise ValueError("Expected an inventoried cold source database.")
        _private(path.parent,True)
    valid=(stat.S_ISDIR(info.st_mode) and mode==0o700) if directory else (
        stat.S_ISREG(info.st_mode) and mode in allowed
        and info.st_nlink==1 and 0<info.st_size<=LIMIT)
    if info.st_uid!=os.geteuid() or not valid:
        raise ValueError("Expected bounded private owner data.")
    return path


def _hash(path,*,cold_source=False):
    _private(path,cold_source=cold_source)
    with path.open("rb") as source:
        return sha256(source.read(LIMIT+1)).hexdigest()


def _sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def _publish(stage,target):
    # Linux atomic rename without replacement. No unsafe emulation.
    libc=ctypes.CDLL(None,use_errno=True)
    rename=libc.renameat2
    rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    rename.restype=ctypes.c_int
    if rename(-100,os.fsencode(stage),-100,os.fsencode(target),1)!=0:
        raise OSError(ctypes.get_errno(),"Recovery destination already exists or atomic publication is unavailable.")
    _sync(target.parent)


def _expected(name, *, lineage=False):
    with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
        if name==ACTIVE[0]:
            for sql in SCHEMA:db.execute(sql)
        else:
            EvidenceStore(db)
            db.execute("""CREATE TABLE IF NOT EXISTS retained_discovery_evidence (
                product TEXT NOT NULL, origin TEXT NOT NULL, content_sha TEXT NOT NULL,
                revision TEXT NOT NULL, PRIMARY KEY(product,origin,content_sha))""")
            if lineage:
                # Evidence-only metadata: no grant, decision approval, owner
                # session or capability. Preserve the complete additive schema
                # and exact bytes; partial/extra tables remain an error.
                db.execute(LINEAGE_PINS)
                db.execute(LINEAGE_ASSERTIONS)
                Provenance(db,lambda product,passage:False)
        return dict(db.execute("select name,sql from sqlite_schema where sql is not null"))


def _validate(path,name):
    _private(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Corrupt or incompatible recovery database.")
        if name==STATEMENT_FILE:
            validate_statement_schema(db)
        if name in ACTIVE:
            schema=dict(db.execute("select name,sql from sqlite_schema where sql is not null"))
            lineage = name==ACTIVE[1] and any(key in schema for key in
                ("local_lineage_pins","local_lineage_assertions","evidence_origins",
                 "evidence_assertion_links","provenance_assertion_lookup"))
            expected=_expected(name,lineage=lineage)
            if name==ACTIVE[1] and "retained_discovery_evidence" not in schema:
                expected.pop("retained_discovery_evidence")
            version=1 if name==ACTIVE[0] else 0
            if schema!=expected or db.execute("PRAGMA user_version").fetchone()!=(version,):
                raise ValueError("Unsupported current database schema.")


def _path(target):
    target=Path(target)
    _private(target.parent,True)
    if not target.is_absolute() or target.name in ("",".","..") or os.path.lexists(target):
        raise ValueError("Recovery requires a new destination, never an overwrite.")
    return target


def _copy_sqlite(source,target):
    _private(source,cold_source=True)
    # Cold workspace only; no copying stale or unknown SQLite sidecars.
    if any(os.path.lexists(str(source)+suffix) for suffix in ("-wal","-shm","-journal")):
        raise ValueError("Close the workspace and use a clean checkpoint before backup.")
    fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    os.close(fd)
    if source.name==STATEMENT_FILE:
        # Exact cold bytes of the immutable historical statement journal.
        with source.open("rb") as origin,target.open("wb") as copy:
            shutil.copyfileobj(origin,copy)
    else:
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro&immutable=1",uri=True)) as origin, closing(sqlite3.connect(target)) as copy:
            origin.execute("PRAGMA trusted_schema=OFF")
            origin.backup(copy)
    _sync(target)


def create_backup(source,target):
    source=_private(source,True);target=_path(target)
    if target.is_relative_to(source):
        raise ValueError("Choose a separate backup location.")
    with own_workspace(source):
        entries={p.name for p in source.iterdir()}-{".productbrain.writer"}
        if not entries<=set(ACTIVE+HISTORICAL) or ACTIVE[0] not in entries:
            raise ValueError("Unknown, active, or unsupported workspace contents; nothing exported.")
        stage=Path(tempfile.mkdtemp(prefix=".pb-backup-",dir=target.parent))
        try:
            files={}
            for name in sorted(entries):
                original=source/name; before=_hash(original,cold_source=True)
                _copy_sqlite(original,stage/name)
                _validate(stage/name,name)
                if _hash(original,cold_source=True)!=before: raise ValueError("Source changed during backup.")
                files[name]=_hash(stage/name)
            manifest=json.dumps({"format":MANIFEST_FORMAT,"files":files},sort_keys=True,separators=(",",":")).encode()
            fd=os.open(stage/MANIFEST,os.O_EXCL|os.O_CREAT|os.O_WRONLY,0o600)
            with os.fdopen(fd,"wb") as f:f.write(manifest);f.flush();os.fsync(f.fileno())
            _sync(stage);_publish(stage,target)
        finally:
            if stage.exists():shutil.rmtree(stage)
    return "backup_created"


def restore_backup(backup,target,expected_manifest_sha256):
    backup=_private(backup,True);target=_path(target)
    if target.is_relative_to(backup):
        raise ValueError("Choose a separate recovery location.")
    with own_workspace(backup):
        if _hash(backup/MANIFEST)!=expected_manifest_sha256:
            raise ValueError("Backup fingerprint does not match the reviewed manifest.")
        manifest=json.loads((backup/MANIFEST).read_text())
        files=manifest.get("files",{})
        if (set(manifest)!={"format","files"} or manifest["format"]!=MANIFEST_FORMAT or not isinstance(files,dict)
            or ACTIVE[0] not in files or not set(files)<=set(ACTIVE+HISTORICAL)
            or set(p.name for p in backup.iterdir())!={MANIFEST,".productbrain.writer",*files}):
            raise ValueError("Unsupported backup inventory.")
        stage=Path(tempfile.mkdtemp(prefix=".pb-recovery-",dir=target.parent))
        try:
            with own_workspace(stage):
                history=stage/"historical-not-authority";history.mkdir(mode=0o700)
                for name,digest in sorted(files.items()):
                    source=backup/name
                    if _hash(source)!=digest:raise ValueError("Backup bytes changed.")
                    destination=(stage if name in ACTIVE else history)/name
                    fd=os.open(destination,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,"wb") as dst,source.open("rb") as src:shutil.copyfileobj(src,dst)
                    if _hash(destination)!=digest or _hash(source)!=digest:
                        raise ValueError("Backup changed while recovering.")
                    _validate(destination,name)
                    if name in HISTORICAL: destination.chmod(0o400)
                    _sync(destination)
                _sync(history);_sync(stage)
                # The stage lock remains held across publication.
                _publish(stage,target)
        finally:
            if stage.exists():shutil.rmtree(stage)
    return "recovered_without_authority"


def recovery_configuration():
    """Installed implementation contract only, never a workspace/backup probe."""
    return {"state":"recovery_configuration","command":"--workspace-recovery",
            "manifest_format":MANIFEST_FORMAT,"database_limit_bytes":LIMIT,
            "active_files":list(ACTIVE),"historical_files":list(HISTORICAL),
            "source":"closed_workspace_only","destination":"new_private_directory",
            "restore_authority":"none","unsupported_inventory":"refused"}


def main(stream=None, report=None):
    """Ordinary offline owner CLI: one explicit request, no service or grants."""
    import sys
    stream=stream or sys.stdin.buffer;report=report or sys.stdout
    try:
        request_bytes=stream.readline(8193)
        if len(request_bytes)>8192 or not request_bytes.endswith(b"\n") or stream.read(1):
            raise ValueError("Expected one bounded request.")
        def pairs(items):
            value={}
            for key,item in items:
                if key in value:raise ValueError("Duplicate request key.")
                value[key]=item
            return value
        request=json.loads(request_bytes,object_pairs_hook=pairs)
        if not isinstance(request,dict):raise ValueError("Expected an object.")
        common={"choice","source","destination"}
        if request.keys()=={"choice"} and request["choice"]=="inspect_configuration":
            result=recovery_configuration()
        elif request.keys()==common and request["choice"]=="create_backup":
            state=create_backup(request["source"],request["destination"])
            result={"state":state,"manifest_sha256":_hash(Path(request["destination"])/MANIFEST)}
        elif request.keys()==common|{"manifest_sha256"} and request["choice"]=="restore_backup":
            if not isinstance(request["manifest_sha256"],str) or len(request["manifest_sha256"])!=64:
                raise ValueError("Expected retained fingerprint.")
            state=restore_backup(request["source"],request["destination"],request["manifest_sha256"])
            result={"state":state,"current_authority":"none"}
        else:raise ValueError("Unknown recovery choice.")
    except (OSError,ValueError,TypeError,AttributeError,RecursionError,WorkspaceBusy,sqlite3.Error):
        print('{"state":"refused"}',file=report)
        return 1
    print(json.dumps(result,separators=(",",":")),file=report)
    return 0
