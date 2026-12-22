"""Owner-reviewed search-only alias for an immediately previous saved case name.

Not a cross-identity association: both endpoints are immutable revisions of
the same case. The ordinary catalogue cannot establish a second identity.
No draft, evidence or product-knowledge journal is written here.
"""
from contextlib import closing
import json
import os
import sqlite3

if __package__:
    from .approval_owner import ApprovalOwner
    from .check_review_owner import CheckReviewOwner
    from .draft_api import action as draft_action
    from .draft_store import _readonly, _validated_body
    from .evidence_api import _private_file
    from .local_approval_store import _digest, _exact, _hex, _require
    from .name_lookup import normalize
else:
    from approval_owner import ApprovalOwner
    from check_review_owner import CheckReviewOwner
    from draft_api import action as draft_action
    from draft_store import _readonly, _validated_body
    from evidence_api import _private_file
    from local_approval_store import _digest, _exact, _hex, _require
    from name_lookup import normalize

FILE="case-search-aliases-v1.sqlite3"
SCOPE={"product","draft","revision","receipt"}
LOCATOR={"reference","start_line","end_line"}
SCHEMA="""CREATE TABLE aliases(product TEXT NOT NULL,draft TEXT NOT NULL,
case_id TEXT NOT NULL,revision INTEGER NOT NULL,normalized TEXT NOT NULL,
receipt TEXT PRIMARY KEY,attempt TEXT NOT NULL UNIQUE,body TEXT NOT NULL,
withdraws TEXT UNIQUE)"""
INDEX="CREATE INDEX alias_scope ON aliases(product,draft,revision,normalized,case_id)"
UNAVAILABLE={"state":"unavailable"}

def _schema(db):
    _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported alias journal")
    actual=dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    _require(actual=={"aliases":SCHEMA,"alias_scope":INDEX},"Unsupported alias schema")

_RECORD_COLUMNS="receipt,attempt,CASE WHEN length(CAST(body AS BLOB))<=8192 THEN body END,withdraws,case_id,normalized,product,draft,revision"
_QUERY_SQL=f"""SELECT {_RECORD_COLUMNS}
FROM aliases INDEXED BY alias_scope WHERE product=? AND draft=? AND revision=? AND normalized=?
AND withdraws IS NULL ORDER BY case_id,receipt LIMIT 101"""

def _decode(rows,owner,scope):
    _require(len(rows)<=100,"Alias history exceeds reviewed bound")
    result=[]
    for receipt,attempt,raw,withdraws,case,normalized,product,draft,revision in rows:
        value=json.loads(raw)
        _require(_digest(value)==receipt and value["workspace"]==owner.workspace_binding
          and value["scope"]==scope and value["case_id"]==case and value["attempt"]==attempt
          and (product,draft,revision)==(scope["product"],scope["draft"],scope["revision"])
          and value["withdraws"]==withdraws and normalize(value["alias"])==normalized,
          "Damaged alias receipt")
        result.append({**value,"receipt":receipt})
    return result

def _records(db,owner,scope):
    _schema(db)
    rows=db.execute(f"""SELECT {_RECORD_COLUMNS}
      FROM aliases WHERE product=? AND draft=? AND revision=? ORDER BY receipt LIMIT 101""",
      (scope["product"],scope["draft"],scope["revision"])).fetchall()
    return _decode(rows,owner,scope)

def _indexed_records(db,owner,scope,normalized):
    """Only the current exact normalized index range, plus each indexed withdrawal.

    A malformed withdrawal must not revive a matching prior-name receipt
    merely because its secondary normalized or scope columns were changed.
    """
    _schema(db)
    originals=_decode(db.execute(_QUERY_SQL,(scope["product"],scope["draft"],scope["revision"],normalized)).fetchall(),
                      owner,scope)
    rows=[]
    for row in originals:
        _require(normalize(row["alias"])==normalized and row["withdraws"] is None,"Damaged alias index")
        rows.append(row)
        revoked=_decode(db.execute(f"SELECT {_RECORD_COLUMNS} FROM aliases WHERE withdraws=? LIMIT 2",
            (row["receipt"],)).fetchall(),owner,scope)
        _require(len(revoked)<=1,"Ambiguous withdrawal")
        if revoked:
            withdrawal=revoked[0]
            _require(withdrawal["case_id"]==row["case_id"] and withdrawal["alias"]==row["alias"]
              and withdrawal["withdraws"]==row["receipt"],"Damaged alias withdrawal")
            rows.append(withdrawal)
    return rows

def _live(owner,scope,case):
    record=draft_action(owner.root,"read_draft",{**scope,"case_id":case})
    _require(record.get("state")=="saved_case","Current saved case unavailable")
    accepted=CheckReviewOwner(owner)._resolve(scope["product"],case)
    basis=accepted["selection"]["basis"]
    _require(basis["draft"]==scope["draft"] and basis["draft_revision"]==scope["revision"]
       and basis["draft_receipt"]==scope["receipt"],"Approve exact current saved case first")
    pins=[{k:pin[k] for k in LOCATOR} for pin in basis["pins"]]
    return record["record"]["case"],accepted["receipt"],pins

def _candidate(owner,scope,case,citation,reason):
    _require(type(scope["revision"]) is int and scope["revision"]>1,"No preceding saved revision")
    _require(isinstance(reason,str) and 1<=len(reason.strip())<=300 and "\x00" not in reason,"Review a reason")
    current,baseline,pins=_live(owner,scope,case)
    _exact(citation,LOCATOR)
    _require(pins.count(citation)==1,"Select the exact current approved citation")
    with closing(_readonly(_private_file(owner.root,"drafts-v1.sqlite3"))) as db:
        _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported saved draft")
        previous=db.execute("SELECT receipt,body FROM draft_revisions WHERE product=? AND draft=? AND revision=? AND length(CAST(body AS BLOB))<=262144",
            (scope["product"],scope["draft"],scope["revision"]-1)).fetchone()
    _require(previous is not None,"No preceding saved revision")
    prior_receipt,body=previous
    prior=next(row for row in _validated_body(json.loads(body))["cases"] if row["id"]==case)
    alias=prior["name"]
    _require(normalize(alias)!=normalize(current["name"]),"No distinct preceding name")
    _require(_live(owner,scope,case)==(current,baseline,pins),"Review changed")
    return {"workspace":owner.workspace_binding,"scope":scope,"case_id":case,
      "alias":alias,"current_name":current["name"],"previous_revision":scope["revision"]-1,
      "previous_receipt":_hex(prior_receipt),"baseline_receipt":baseline,
      "citation":citation,"reason":reason.strip()}

def _initialize(db):
    _require(db.execute("PRAGMA user_version").fetchone()==(0,) and
      not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone(),"Unsupported alias journal")
    with db:
        db.execute("BEGIN IMMEDIATE");db.execute(SCHEMA);db.execute(INDEX);db.execute("PRAGMA user_version=1")

def _active(rows):
    withdrawn={r["withdraws"] for r in rows if r["withdraws"] is not None}
    return [r for r in rows if r["withdraws"] is None and r["receipt"] not in withdrawn]

def action(owner,operation,data):
    try:
        _require(isinstance(owner,ApprovalOwner),"Authenticated owner required")
        operations={"read_case_aliases","review_case_alias","record_case_alias","review_case_alias_withdrawal","withdraw_case_alias"}
        _require(operation in operations,"Unsupported alias action")
        read=operation=="read_case_aliases"
        indexed=read and isinstance(data,dict) and "query" in data
        withdrawing=operation in {"review_case_alias_withdrawal","withdraw_case_alias"}
        commit=operation in {"record_case_alias","withdraw_case_alias"}
        fields=(SCOPE|{"query"} if indexed else SCOPE) if read else SCOPE|{"case_id","citation","reason"}|({"target"} if withdrawing else set())|({"attempt","choice","review_digest"} if commit else set())
        _exact(data,fields)
        normalized=normalize(data["query"]) if indexed else None
        scope={k:data[k] for k in SCOPE}
        for k in ("product","draft","receipt"):_hex(scope[k])
        _require(type(scope["revision"]) is int and scope["revision"]>0,"Exact saved revision required")
        snapshot=draft_action(owner.root,"read_draft",{"product":scope["product"],"draft":scope["draft"],"mode":"latest_saved"})
        _require(snapshot.get("state")=="draft" and all(snapshot["record"][k]==scope[k] for k in SCOPE),"Saved scope changed")
        path=_private_file(owner.root,FILE)
        def load():
            if not path.exists():return []
            with closing(owner._open(path,read_only=True)) as db:
                return _indexed_records(db,owner,scope,normalized) if indexed else _records(db,owner,scope)
        rows=load()
        if read:
            result=[]
            for row in _active(rows):
                try:
                    current=_candidate(owner,scope,row["case_id"],row["citation"],row["reason"])
                    if current=={k:row[k] for k in current}:
                        result.append({k:row[k] for k in ("case_id","alias","receipt","current_name")})
                except (KeyError,TypeError,ValueError,StopIteration):continue
            if indexed:
                # A candidate is only a historical search name, never an
                # inferred identity. Recheck indexed history/revocation and
                # exact latest saved scope before returning bounded results.
                _require(len({row["case_id"] for row in result})==len(result)<=50,"Ambiguous alias receipt")
                _require(load()==rows and draft_action(owner.root,"read_draft",{"product":scope["product"],
                    "draft":scope["draft"],"mode":"latest_saved"})==snapshot,"Alias or saved scope changed")
                return {"state":"case_alias_matches","rows":result,"ambiguous":len(result)>1}
            return {"state":"case_aliases","rows":result}
        case=_hex(data["case_id"])
        candidate=_candidate(owner,scope,case,data["citation"],data["reason"])
        target=_hex(data["target"],64) if withdrawing else None
        preview={**candidate,"withdraws":target}
        review_digest=_digest({**preview,"session":owner.session})
        if commit:
            _require(data["choice"]==("withdraw_alias" if withdrawing else "retain_alias") and
              data["review_digest"]==review_digest,"Review exact alias first")
            attempt=_hex(data["attempt"])
            body={**preview,"attempt":attempt};receipt=_digest(body)
            previous_attempt=[r for r in rows if r["attempt"]==attempt]
            if previous_attempt:
                _require(previous_attempt==[{**body,"receipt":receipt}],"Alias attempt changed")
                return {"state":"alias_recorded","receipt":receipt}
        existing=[r for r in _active(rows) if r["case_id"]==case]
        if withdrawing:
            _require(len(existing)==1 and existing[0]["receipt"]==target,"Exact active alias unavailable")
        else:_require(not existing,"Withdraw current alias before retaining another")
        if not commit:return {"state":"alias_review","review_digest":review_digest,"review":preview}
        if not path.exists():
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):pass
            with closing(owner._open(path)) as db:_initialize(db)
        with closing(owner._open(path)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                _require(_records(db,owner,scope)==rows and _candidate(owner,scope,case,data["citation"],data["reason"])==candidate,"Alias review changed")
                db.execute("INSERT INTO aliases VALUES (?,?,?,?,?,?,?,?,?)",(scope["product"],scope["draft"],case,scope["revision"],normalize(candidate["alias"]),receipt,attempt,json.dumps(body,sort_keys=True),target))
        return {"state":"alias_recorded","receipt":receipt}
    except (OSError,ValueError,TypeError,KeyError,StopIteration,sqlite3.Error):return dict(UNAVAILABLE)
