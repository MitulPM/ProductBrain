"""Independent exact empty-workspace storage witness for disposable guest only.

This is a read-only source helper, not a provider/network or Quit witness.
Unknown stores, live sidecars, schema changes or nonzero records stay held.
"""
from contextlib import closing
from pathlib import Path
import os
import re
import sqlite3
import stat

DRAFT="drafts-v1.sqlite3"
OPTIONAL_EMPTY={
    "evidence-v1.sqlite3":{"evidence_revisions","explicit_evidence_revisions","retained_discovery_evidence","evidence_ingestion_policy"},
    "local-approvals-v1.sqlite3":{"approvals"},
}
OWNER=".productbrain.owner.json"
WRITER=".productbrain.writer"
ID=re.compile(r"[0-9a-f]{32}")


class Held(ValueError):pass


def require(ok):
    if not ok:raise Held("exact ordinary empty workspace held")


def identity(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1 and
            stat.S_IMODE(info.st_mode)==0o600 and path.resolve()==path and info.st_size<=8*1024**2)
    return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def verify_empty(workspace,*,owner_live):
    require(type(owner_live) is bool)
    info=workspace.lstat()
    require(workspace.resolve()==workspace and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700)
    names={p.name for p in workspace.iterdir()}
    required={DRAFT,WRITER}|({OWNER} if owner_live else set())
    require(required<=names and names<=required|set(OPTIONAL_EMPTY))
    if owner_live:
        identity(workspace/OWNER)
    identity(workspace/WRITER)
    found=None
    for name in sorted(names-{OWNER,WRITER}):
        path=workspace/name;before=identity(path)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None,timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
            tables=db.execute("SELECT name,type,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' AND type != 'index' ORDER BY name").fetchall()
            require(all(kind=="table" and type(sql) is str and sql.upper().startswith("CREATE TABLE ") for _,kind,sql in tables))
            table_names={table for table,_,_ in tables}
            if name==DRAFT:
                require(db.execute("PRAGMA user_version").fetchone()[0]==1 and table_names=={"draft_workspace","draft_heads","draft_revisions"})
                rows=db.execute("SELECT slot,product,draft,seed_case FROM draft_workspace LIMIT 2").fetchall()
                require(len(rows)==1 and rows[0][0]==1 and all(type(key) is str and ID.fullmatch(key) for key in rows[0][1:]) and len(set(rows[0][1:]))==3)
                require(db.execute("SELECT count(*) FROM draft_heads").fetchone()[0]==0 and db.execute("SELECT count(*) FROM draft_revisions").fetchone()[0]==0)
                found=rows[0][1:]
            else:
                require(table_names and table_names<=OPTIONAL_EMPTY[name])
                for table in sorted(table_names):
                    # Fixed literal allowlist; no renderer or arbitrary SQL.
                    require(db.execute('SELECT count(*) FROM "'+table+'"').fetchone()[0]==0)
        require(identity(path)==before)
    require(found is not None)
    after=workspace.lstat()
    require((after.st_dev,after.st_ino,after.st_uid,after.st_mode)==(info.st_dev,info.st_ino,info.st_uid,info.st_mode)
            and {p.name for p in workspace.iterdir()}==names)
    return found  # Only in-process comparison; never emit opaque IDs.
