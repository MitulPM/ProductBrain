"""Owner-explicit local findings from two exact recorded builds, never a new verification."""
from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3
import stat
import time

if __package__:
    from .build_report_owner import read_build_reports
    from .check_review_owner import CheckReviewOwner
    from .evidence_api import _private_file
    from .local_approval_store import _hex, _require, _exact
    from .ordinary_suspend_barrier import arm as suspend_barrier
    from .local_jobs import LocalJobs, JobUnavailable, _SCHEMA, _MAX_BYTES, _body, _transaction
else:
    from build_report_owner import read_build_reports
    from check_review_owner import CheckReviewOwner
    from evidence_api import _private_file
    from local_approval_store import _hex, _require, _exact
    from ordinary_suspend_barrier import arm as suspend_barrier
    from local_jobs import LocalJobs, JobUnavailable, _SCHEMA, _MAX_BYTES, _body, _transaction

FILE="local-build-investigations-v1.sqlite3"
_MAX_JOBS=1000
OPERATIONS={"prepare_build_investigation","read_build_investigation","run_build_investigation","cancel_build_investigation"}
_UNAVAILABLE={"state":"unavailable"}
_SCOPE=("product","case_id","baseline_receipt","check_receipt")
_KEYS=(*_SCOPE,"original","selected","assertion")


def _digest(value):
    return sha256(_body(value).encode("ascii")).hexdigest()


def _validate_schema(db):
    _require(db.execute("PRAGMA user_version").fetchone()==(1,) and
             dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))==
             dict(zip(("jobs","results"),_SCHEMA,strict=True)),"Unsupported investigation journal.")


def _select(owner,raw):
    _exact(raw,_KEYS)
    scope={k:_hex(raw[k]) for k in _SCOPE}
    _require(raw["assertion"] in ("billing","comment"),"Unknown assertion.")
    for key in ("original","selected"):
        _exact(raw[key],("run","receipt"));_hex(raw[key]["run"]);_hex(raw[key]["receipt"])
    _require(raw["original"]["run"]!=raw["selected"]["run"] and
        raw["original"]["receipt"]!=raw["selected"]["receipt"],"Choose two distinct recorded builds.")
    reply=read_build_reports(owner,scope)
    _require(reply.get("state")=="build_reports","No exact reviewed checks.")
    def exact(key):
        target=raw[key]
        rows=[r for r in reply["runs"] if r["run"]==target["run"] or r["receipt"]==target["receipt"]]
        _require(len(rows)==1 and all(rows[0][k]==target[k] for k in target),"Exact report unavailable.")
        return rows[0]
    original,selected=exact("original"),exact("selected")
    _require(original["environment"]==selected["environment"] and original["artifact_digest"]!=selected["artifact_digest"],
             "Choose distinct builds in the same recorded environment.")
    left,right=({c["id"]:c for c in report["checks"]} for report in (original,selected))
    assertion=raw["assertion"]
    _require(left[assertion]["status"]=="mismatch" and right[assertion]["status"]=="pass","No recorded mismatch comparison.")
    for key in ("billing","comment"):
        a,b=left[key],right[key]
        _require(a["expected"]==b["expected"] and type(a["expected"]) is type(b["expected"]) and a["unit"]==b["unit"] and
                 not a["more_observations"] and not b["more_observations"],"Incomplete or incompatible recorded checks.")
    _require(left[assertion]["observations"] and right[assertion]["observations"],"Missing qualifying observations.")
    accepted=owner._resolve(scope["product"],scope["case_id"])
    _require(accepted.get("state")=="accepted" and accepted.get("receipt")==scope["baseline_receipt"],
             "No current exact accepted baseline.")
    basis=accepted["selection"]["basis"]
    _require(basis["product"]==scope["product"] and basis["case_id"]==scope["case_id"] and
             1<=len(basis["pins"])<=16,"Accepted evidence scope unavailable.")
    baseline={"receipt":accepted["receipt"],"version":accepted["version"],
              "pins":[{k:pin[k] for k in ("reference","source_id","start_line","end_line","digest")} for pin in basis["pins"]]}
    # Retain exact report identity and input hashes, not a second private copy.
    body={"kind":"recorded-build-comparison-v1","workspace":owner.approval.workspace_binding,
          "scope":scope,"original":raw["original"],"selected":raw["selected"],"assertion":assertion,
          "original_sha":_digest(original),"selected_sha":_digest(selected),"baseline_sha":_digest(baseline)}
    finding={"kind":"recorded-build-comparison-v1","assertion":assertion,"scope":scope,
             "original":original,"selected":selected,"baseline":baseline,
             "finding":"selected_build_check_matched","cause":"unknown","deployment":"unknown",
             "replacement":"not_established","policy_changed":False}
    _body(finding)
    return body,finding


def _state(jobs,ident,body,finding,*,now=None):
    description=jobs.describe(ident)
    if description is None:return {"state":"not_started","id":ident}
    _require(description["input"]==body and description["input_digest"]==_digest(body),
             "Saved job no longer matches exact reports.")
    state=description["state"]
    if state=="done":
        saved=jobs.recover(ident)
        _require(saved is not None and saved["result"]==finding,"Saved finding no longer matches exact reports.")
        return {"state":"finding","id":ident,"receipt":saved["receipt"],"result":saved["result"]}
    _require(state in ("pending","leased","cancelled","failed"),"Unknown job state.")
    if state in ("pending","leased"):
        ready,expires=jobs.db.execute("SELECT ready,expires FROM jobs WHERE id=?",(ident,)).fetchone()
        when=ready if state=="pending" else expires
        _require(type(when) is int and when>=0,"Invalid job time.")
        return {"state":state,"id":ident,"can_resume":(now if now is not None else jobs.now())>=when}
    return {"state":state,"id":ident}


def action(owner,operation,raw):
    if operation not in OPERATIONS:return dict(_UNAVAILABLE)
    try:
        _require(isinstance(owner,CheckReviewOwner),"Authenticated desktop owner required.")
        body,finding=_select(owner,raw)
        digest=_digest(body);ident="build-find-"+digest
        path=_private_file(owner.approval.root,FILE)
        if not path.exists():
            if operation!="prepare_build_investigation":
                return {"state":"not_started","id":ident} if operation=="read_build_investigation" else dict(_UNAVAILABLE)
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):pass
        info=path.lstat()
        _require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode)==0o600 and
                 info.st_uid==os.geteuid() and info.st_nlink==1,"Untrusted investigation journal.")
        # No read route creates or initializes the journal. The serialized
        # owner alone may mutate this separately typed job store.
        if operation=="read_build_investigation":
            with closing(owner.approval._open(path,read_only=True)) as db:
                _validate_schema(db)
                # LocalJobs initializer writes PRAGMAs/transaction: use its
                # read methods against the validated read-only handle.
                jobs=object.__new__(LocalJobs);jobs.db=db
                jobs.now=lambda:time.time_ns()//1_000_000
                reply=_state(jobs,ident,body,finding)
                _require(_select(owner,raw)==(body,finding),"Recorded scope changed.")
                return reply
        with closing(owner.approval._open(path)) as db:
            version=db.execute("PRAGMA user_version").fetchone()
            if version!=(0,):_validate_schema(db)
            jobs=LocalJobs(db);_validate_schema(db)
            if operation=="prepare_build_investigation":
                _require(_select(owner,raw)==(body,finding),"Recorded scope changed.")
                # Match the recovery inventory bound before adding a new job,
                # so an ordinary finding cannot make its own backup unsupported.
                _require(jobs.describe(ident) is not None or
                         db.execute("SELECT count(*) FROM jobs").fetchone()[0]<_MAX_JOBS,
                         "The bounded local finding journal is full.")
                jobs.enqueue(ident,body)
            elif operation=="cancel_build_investigation":
                _require(_select(owner,raw)==(body,finding),"Recorded scope changed.")
                with _transaction(db):
                    present=jobs.describe(ident)
                    _require(present is not None and present["input"]==body,"No exact pending work.")
                    db.execute("UPDATE jobs SET state='cancelled',expires=NULL WHERE id=? AND digest=? AND state IN ('pending','leased')",(ident,digest))
            elif operation=="run_build_investigation":
                existing=_state(jobs,ident,body,finding)
                if existing.get("can_resume"):
                    barrier=suspend_barrier(owner.approval,ident)
                    lease=jobs.claim(ident)
                    if lease:
                        if barrier is not None:barrier.at("postclaim")
                        # Recheck the exact owner-bound source and receipt after
                        # acquiring the lease and before committing a finding.
                        if _select(owner,raw)!=(body,finding):
                            jobs.retry(lease)
                            return dict(_UNAVAILABLE)
                        jobs.complete(lease,finding)
                        if barrier is not None:barrier.at("postcomplete")
            reply=_state(jobs,ident,body,finding)
            _require(_select(owner,raw)==(body,finding),"Recorded scope changed.")
            return reply
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,sqlite3.Error,OSError):
        return dict(_UNAVAILABLE)

def validate_historical(db):
    """Validate exact typed bytes for archive only. Never restore runnable work."""
    _validate_schema(db)
    _require(db.execute("SELECT count(*) FROM jobs").fetchone()[0]<=_MAX_JOBS,"Investigation archive over bound.")
    _require(not db.execute("SELECT 1 FROM jobs WHERE typeof(body)!='text' OR length(CAST(body AS BLOB))>? LIMIT 1",(_MAX_BYTES,)).fetchone()
             and not db.execute("SELECT 1 FROM results WHERE typeof(result)!='text' OR length(CAST(result AS BLOB))>? LIMIT 1",(_MAX_BYTES,)).fetchone(),
             "Oversized or malformed archived job.")
    rows=db.execute("SELECT id,body,digest,state,ready,fence,expires FROM jobs").fetchall()
    for ident,raw,digest,state,ready,fence,expires in rows:
        value=json.loads(raw)
        _exact(value,("kind","workspace","scope","original","selected","assertion","original_sha","selected_sha","baseline_sha"))
        _require(value["kind"]=="recorded-build-comparison-v1" and value["assertion"] in ("billing","comment"),"Unknown archived job type.")
        _hex(value["workspace"]);_exact(value["scope"],_SCOPE)
        for key in _SCOPE:_hex(value["scope"][key])
        _hex(value["baseline_sha"],64)
        for key in ("original","selected"):
            _exact(value[key],("run","receipt"))
            _hex(value[key]["run"]);_hex(value[key]["receipt"]);_hex(value[key+"_sha"],64)
        _require(raw==_body(value) and digest==_digest(value) and ident=="build-find-"+digest and
                 type(ready) is int and ready>=0 and type(fence) is int and 0<=fence<=4 and
                 state in ("pending","leased","done","cancelled","failed") and
                 (state not in ("leased","done") or fence>=1) and
                 ((type(expires) is int and expires>=0) if state=="leased" else expires is None),"Damaged archived job.")
        result=db.execute("SELECT input_digest,result,receipt FROM results WHERE job=?",(ident,)).fetchone()
        _require((state=="done")==bool(result),"Damaged archived result state.")
        if result:
            input_digest,encoded,receipt=result
            finding=json.loads(encoded)
            _exact(finding,("kind","assertion","scope","original","selected","baseline","finding","cause","deployment","replacement","policy_changed"))
            _exact(finding["baseline"],("receipt","version","pins"))
            _require(type(finding["baseline"]["version"]) is int and finding["baseline"]["version"]>0 and
                     type(finding["baseline"]["pins"]) is list and 1<=len(finding["baseline"]["pins"])<=16,"Unknown archived baseline.")
            for pin in finding["baseline"]["pins"]:
                _exact(pin,("reference","source_id","start_line","end_line","digest"))
                _hex(pin["digest"],64)
                _require(type(pin["reference"]) is str and type(pin["source_id"]) is str and
                         ((pin["start_line"] is None and pin["end_line"] is None) or
                          (type(pin["start_line"]) is int and type(pin["end_line"]) is int and
                           1<=pin["start_line"]<=pin["end_line"])),"Invalid archived citation.")
            _require(encoded==_body(finding) and input_digest==digest and
                     receipt==sha256((ident+":"+digest+":"+encoded).encode("ascii")).hexdigest() and
                     finding["kind"]==value["kind"] and finding["assertion"]==value["assertion"] and
                     finding["scope"]==value["scope"] and _digest(finding["baseline"])==value["baseline_sha"] and
                     finding["baseline"]["receipt"]==value["scope"]["baseline_receipt"] and finding["finding"]=="selected_build_check_matched" and
                     finding["cause"]==finding["deployment"]=="unknown" and
                     finding["replacement"]=="not_established" and finding["policy_changed"] is False,
                     "Damaged archived finding.")
            for key in ("original","selected"):
                _require(isinstance(finding[key],dict) and all(k in finding[key] for k in value[key]) and
                         all(finding[key][k]==value[key][k] for k in value[key]) and _digest(finding[key])==value[key+"_sha"],
                         "Archived report differs from exact input.")
