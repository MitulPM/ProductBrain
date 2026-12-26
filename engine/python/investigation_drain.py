"""Explicit owner-local cancellation of retained never-launched manual jobs.

No execution, provider, agent grant or external transfer. A bounded complete
inventory is reviewed and checked again transactionally before cancellation.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

if __package__:
    from .approval_owner import ApprovalOwner
    from .draft_store import _readonly, _id, _validated_body
    from .investigation import _file, _selection, _packet, QUESTION, STORE
    from .local_jobs import _SCHEMA, _MAX_BYTES, _body, JobUnavailable
else:
    from approval_owner import ApprovalOwner
    from draft_store import _readonly, _id, _validated_body
    from investigation import _file, _selection, _packet, QUESTION, STORE
    from local_jobs import _SCHEMA, _MAX_BYTES, _body, JobUnavailable

UNAVAILABLE={"state":"unavailable"}
LIMIT=50
SHAPE={"product","draft","revision","case","receipt"}


def _require(ok):
    if not ok:raise JobUnavailable("Exact local drain inventory unavailable.")


def _snapshot(root,scope,jobs):
    with closing(_readonly(_file(root,"drafts-v1.sqlite3"))) as draft:
        _require(draft.execute("PRAGMA user_version").fetchone()==(1,))
        head=draft.execute("""SELECT r.revision,r.receipt,r.body FROM draft_workspace w
          JOIN draft_heads h ON h.product=w.product AND h.draft=w.draft
          JOIN draft_revisions r ON r.product=h.product AND r.draft=h.draft AND r.revision=h.revision
          WHERE w.slot=1 AND w.product=? AND w.draft=? AND length(CAST(r.body AS BLOB))<=262144""",
          (scope["product"],scope["draft"])).fetchone()
        _require(head is not None and head[:2]==(scope["revision"],scope["receipt"]))
        _require(_validated_body(json.loads(head[2]))["active_case"]==scope["case"])
        if jobs is None:return []
        _require(jobs.execute("PRAGMA user_version").fetchone()==(1,))
        _require(dict(jobs.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))==dict(zip(("jobs","results"),_SCHEMA,strict=True)))
        # Ordinary manual descriptors never acquire leases or results. Other
        # states are not silently cancelled or omitted by this narrow tool.
        _require(jobs.execute("SELECT count(*) FROM results").fetchone()==(0,))
        _require(jobs.execute("SELECT count(*) FROM jobs").fetchone()[0]<=LIMIT)
        rows=jobs.execute("SELECT id,body,digest,state,ready,fence,expires FROM jobs ORDER BY id").fetchall()
        result=[]
        for ident,raw,digest,state,ready,fence,expires in rows:
            _require(state in ("pending","cancelled") and fence==0 and expires is None and type(ready) is int and ready>=0)
            _require(type(raw) is str and len(raw)<=_MAX_BYTES)
            body=json.loads(raw);sel=body.get("selection")
            _require(type(body) is dict and set(body)=={"selection","question","packet_digest","destination"} and _selection(sel)
                     and all(sel[k]==scope[k] for k in ("product","draft")) and sel["revision"]<=scope["revision"]
                     and body["question"]==QUESTION and body["destination"]=="manual" and _body(body)==raw
                     and sha256(raw.encode("ascii")).hexdigest()==digest)
            historical=draft.execute("""SELECT receipt,body FROM draft_revisions
                WHERE product=? AND draft=? AND revision=? AND length(CAST(body AS BLOB))<=262144""",
                (sel["product"],sel["draft"],sel["revision"])).fetchone()
            _require(historical is not None);_id(historical[0])
            packet=_packet({"body":_validated_body(json.loads(historical[1]))},sel)
            _require(packet.get("state")=="prepared" and packet["digest"]==body["packet_digest"] and ident=="investigation-"+packet["digest"])
            result.append({"id":ident,"description":body,"receipt":digest,"state":state,"saved_receipt":historical[0],"case_name":packet["case"]})
        return result


def action(owner,value,*,confirm=False):
    try:
        _require(isinstance(owner,ApprovalOwner) and type(value) is dict and set(value)==SHAPE|({"review","choice"} if confirm else set()))
        scope={k:value[k] for k in SHAPE}
        _require(_selection({k:scope[k] for k in SHAPE-{"receipt"}}) and _id(scope["receipt"])==scope["receipt"])
        if confirm:_require(value["choice"]=="cancel_pending" and isinstance(value["review"],str) and re.fullmatch(r"[0-9a-f]{64}",value["review"]))
        root=Path(owner.root);info=root.stat()
        _require(info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700)
        path=_file(root,STORE)
        def review(rows):
            exact={"scope":scope,"rows":rows,"session":owner.session,"workspace":owner.workspace_binding}
            return sha256(json.dumps(exact,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()
        if not path.exists():
            _require(not confirm and _snapshot(root,scope,None)==[])
            return {"state":"drain_review","review":review([]),"pending":0,"descriptions":[]}
        file=path.lstat()
        _require(stat.S_ISREG(file.st_mode) and file.st_uid==os.geteuid() and file.st_nlink==1 and stat.S_IMODE(file.st_mode) in (0o600,0o644))
        if confirm:
            with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
                db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA foreign_keys=ON");db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                try:
                    rows=_snapshot(root,scope,db)
                    pending=sum(r["state"]=="pending" for r in rows)
                    _require(pending>0 and review(rows)==value["review"])
                    changed=db.execute("UPDATE jobs SET state='cancelled',expires=NULL WHERE state='pending'")
                    _require(changed.rowcount==pending)
                    updated=_snapshot(root,scope,db)
                    _require(updated==[{**row,"state":"cancelled"} for row in rows])
                    db.commit()
                except BaseException:
                    db.rollback();raise
            return {"state":"drained","cancelled":pending,"descriptions":updated}
        with closing(_readonly(path)) as db:
            rows=_snapshot(root,scope,db)
            _require(_snapshot(root,scope,db)==rows)
        return {"state":"drain_review","review":review(rows),"pending":sum(r["state"]=="pending" for r in rows),"descriptions":rows}
    except (AttributeError,KeyError,TypeError,ValueError,OSError,sqlite3.Error):return dict(UNAVAILABLE)
