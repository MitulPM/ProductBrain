"""Owner-selected memo evidence, not approved product knowledge.

The file's claimed effective time is explicit metadata. Only the owner process
sets the recorded clock; no source date or previously existing attachment
is retroactively assigned a recorded time.
"""
import base64
import binascii
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

if __package__:
    from .draft_store import _readonly, _id, _validated_body
    from .evidence_api import _private_file, MAX_BASE64, MAX_UPLOAD
    from .evidence_store import EvidenceStore, EvidenceReader, _write, _validate
    from .local_approval_store import _utc
else:
    from draft_store import _readonly, _id, _validated_body
    from evidence_api import _private_file, MAX_BASE64, MAX_UPLOAD
    from evidence_store import EvidenceStore, EvidenceReader, _write, _validate
    from local_approval_store import _utc

_SCHEMA="""CREATE TABLE IF NOT EXISTS historical_memos(
 product TEXT NOT NULL, case_id TEXT NOT NULL, revision TEXT NOT NULL,
 caption TEXT NOT NULL, digest TEXT NOT NULL, effective_from TEXT NOT NULL, recorded_at TEXT NOT NULL,
 PRIMARY KEY(product,case_id,revision), UNIQUE(product,case_id,caption,digest,effective_from))"""

def _stamp(value):
    return _utc(value).astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")

def _scope(root,value):
    product,case_id=_id(value["product"]),_id(value["case_id"])
    with closing(_readonly(_private_file(root,"drafts-v1.sqlite3"))) as db:
        if db.execute("PRAGMA user_version").fetchone()!=(1,):
            return None
        row=db.execute("""SELECT r.body FROM draft_workspace w
            JOIN draft_heads h ON (h.product,h.draft)=(w.product,w.draft)
            JOIN draft_revisions r ON (r.product,r.draft,r.revision)=(h.product,h.draft,h.revision)
            WHERE w.slot=1 AND w.product=? AND length(CAST(r.body AS BLOB))<=262144""",(product,)).fetchone()
        if row is None or not any(case["id"]==case_id for case in _validated_body(json.loads(row[0]))["cases"]):
            return None
    return product,case_id

def _read_row(reader,product,row):
    revision,caption,digest,effective,recorded=row
    ref=_id(revision)+"#text"
    source=reader.passage(product,ref)
    if source["caption"]!=caption or sha256(source["raw"]).hexdigest()!=digest or _stamp(effective)!=effective or _stamp(recorded)!=recorded:
        raise ValueError("Memo bytes or clocks could not be verified.")
    return {"reference":ref,"source_id":source["source_id"],"caption":caption,"digest":digest,
        "asserted_effective_from":effective,"recorded_at":recorded,"authority":"unreviewed_evidence"}

def action(workspace,name,value,*,clock=None):
    denied={"state":"unavailable"}
    root=Path(workspace)
    if type(value) is not dict:
        return denied
    try:
        scope={"product","case_id"}
        if name=="record_historical_memo":
            if set(value)!=scope|{"caption","bytes","asserted_effective_from"}:
                return denied
        elif name=="read_historical_memos":
            if set(value) not in (scope,scope|{"effective_at","recorded_at"}):
                return denied
        else:
            return denied
        ids=_scope(root,value)
        if ids is None:
            return denied
        product,case_id=ids
        now=(clock or (lambda:datetime.now(timezone.utc)))()
        recorded=_stamp(now.isoformat().replace("+00:00","Z"))
        path=_private_file(root,"evidence-v1.sqlite3")
        if name=="record_historical_memo":
            caption,encoded=value["caption"],value["bytes"]
            if (not isinstance(caption,str) or not caption or len(caption.encode("utf-8"))>512
                or any(c in caption for c in "/\\\0\r\n") or not isinstance(encoded,str) or len(encoded)>MAX_BASE64):
                return denied
            effective=_stamp(value["asserted_effective_from"])
            raw=base64.b64decode(encoded,validate=True)
            if len(raw)>MAX_UPLOAD or not raw:
                return denied
            digest=sha256(raw).hexdigest()
            offsets=_validate(raw)
            with closing(sqlite3.connect(path,isolation_level=None)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                reader=EvidenceStore(db)
                with _write(db):
                    db.execute(_SCHEMA)
                    old=db.execute("""SELECT revision,caption,digest,effective_from,recorded_at FROM historical_memos
                        WHERE product=? AND case_id=? AND caption=? AND digest=? AND effective_from=?""",
                        (product,case_id,caption,digest,effective)).fetchone()
                    if old is None:
                        revision,source=uuid4().hex,uuid4().hex
                        db.execute("INSERT INTO evidence_revisions VALUES (?,?,?,?,?,?,?,?)",(product,source,revision,caption,raw,digest,"utf-8",json.dumps(offsets)))
                        db.execute("INSERT INTO historical_memos VALUES (?,?,?,?,?,?,?)",(product,case_id,revision,caption,digest,effective,recorded))
                        old=(revision,caption,digest,effective,recorded)
                    result=_read_row(reader,product,old)
            return {"state":"memo_recorded","product":product,"case_id":case_id,"memo":result}
        at=_stamp(value["effective_at"]) if "effective_at" in value else recorded
        known=_stamp(value["recorded_at"]) if "recorded_at" in value else recorded
        if known>recorded:
            return denied
        rows=[]
        if path.exists():
            with closing(_readonly(path)) as db:
                reader=EvidenceReader(db)
                if reader._has_table("historical_memos"):
                    rows=db.execute("""SELECT revision,caption,digest,effective_from,recorded_at FROM historical_memos
                        WHERE product=? AND case_id=? AND effective_from<=? AND recorded_at<=?
                        ORDER BY recorded_at DESC,revision LIMIT 21""",(product,case_id,at,known)).fetchall()
                    memos=[_read_row(reader,product,row) for row in rows[:20]]
                else:
                    memos=[]
        else:
            memos=[]
        return {"state":"historical_memos","product":product,"case_id":case_id,
            "effective_at":at,"recorded_at":known,"memos":memos,"partial":len(rows)>20}
    except (KeyError,TypeError,ValueError,LookupError,sqlite3.Error,OSError,binascii.Error):
        return denied
