"""Owner-reviewed reconsideration over exact retained count observations.

The initial ordinary contract is a fixed UTC period and one retained source,
not an automatic connector scan or a causal/knowledge approval.
"""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
import sqlite3
from uuid import uuid4

if __package__:
    from .approval_owner import ApprovalOwner
    from .check_review_owner import CheckReviewOwner
    from .draft_api import action as draft
    from .evidence_api import _private_file
    from .local_approval_store import _exact,_hex,_require
    from .local_measurements import _SCOPE,_FILE as MEASUREMENTS,_load as load_measurement,_pin,_hash,_canonical,_stamp
    from .reconsideration_rules import Aggregate,Basis,Rule,Watch,Event,evaluate
else:
    from approval_owner import ApprovalOwner
    from check_review_owner import CheckReviewOwner
    from draft_api import action as draft
    from evidence_api import _private_file
    from local_approval_store import _exact,_hex,_require
    from local_measurements import _SCOPE,_FILE as MEASUREMENTS,_load as load_measurement,_pin,_hash,_canonical,_stamp
    from reconsideration_rules import Aggregate,Basis,Rule,Watch,Event,evaluate

FILE="local-measurement-watches-v1.sqlite3"
OPERATIONS={"read_measurement_watch","review_measurement_watch","retain_measurement_watch",
            "evaluate_measurement_watch","suspend_measurement_watch"}
RULE_FIELDS={"observation_id","open_op","threshold","reset_op","reset","reason"}
UNAVAILABLE={"state":"unavailable"}
DDL_RULE="""CREATE TABLE watch_rules(receipt TEXT PRIMARY KEY,attempt TEXT NOT NULL UNIQUE,
workspace TEXT NOT NULL,product TEXT NOT NULL,case_id TEXT NOT NULL,body TEXT NOT NULL,digest TEXT NOT NULL)"""
DDL_EVENTS="""CREATE TABLE watch_steps(receipt TEXT PRIMARY KEY,attempt TEXT NOT NULL UNIQUE,
rule_id TEXT NOT NULL,body TEXT NOT NULL,digest TEXT NOT NULL)"""
MAX_STEPS=100


def _scope(owner,raw):
    scope={k:raw[k] for k in _SCOPE}
    current=draft(owner.root,"read_draft",{"product":scope["product"],"draft":scope["draft"],"mode":"latest_saved"})
    _require(current.get("state")=="draft" and all(current["record"][k]==scope[k] for k in ("product","draft","revision","receipt"))
             and draft(owner.root,"read_draft",scope).get("state")=="saved_case","Current exact saved case required.")
    return scope


def _approval(owner,scope):
    current=CheckReviewOwner(owner)._resolve(scope["product"],scope["case_id"])
    basis=current["selection"]["basis"]
    _require(current["state"]=="accepted" and basis["draft"]==scope["draft"] and
             basis["draft_revision"]==scope["revision"] and basis["draft_receipt"]==scope["receipt"],
             "The exact current saved case must be approved first.")
    return _hex(current["receipt"])


def _measurement(owner,scope,receipt):
    path=_private_file(owner.root,MEASUREMENTS)
    with closing(owner._open(path,read_only=True)) as db:
        _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported measurement journal.")
        row=db.execute("""SELECT receipt,attempt,body,digest FROM measurements
            WHERE workspace=? AND product=? AND case_id=? AND receipt=? AND length(CAST(body AS BLOB))<=32768""",
            (owner.workspace_binding,scope["product"],scope["case_id"],_hex(receipt))).fetchone()
        _require(row is not None,"Exact retained observation required.")
        value=load_measurement(row,owner,scope)
    _require(value["scope"]==scope,"Historical observation cannot evaluate the current rule.")
    pinned,_,corrected=_pin(owner,scope["product"],{k:value["pin"][k] for k in ("reference","start_line","end_line")})
    _require(pinned==value["pin"] and not corrected,"Current original observation source required.")
    return value


def _epoch(value):
    parsed=_stamp(value)
    _require(parsed.microsecond==0,"This count watch uses exact whole-second UTC periods.")
    return int(parsed.timestamp())


def _basis(owner,scope,value,alignment):
    m=value["measurement"];w=m["window"]
    _require(m["unit"]=="count" and m["definition"].strip() and m["cohort"].strip() and w["zone"]=="UTC"
             and w["cadence"].strip(),"Choose a defined count, cohort and explicit fixed UTC reporting period.")
    start,end=_epoch(w["start"]),_epoch(w["end"])
    return Basis(owner.workspace_binding,scope["product"],_hash(m["metric"]),m["definitionRevision"],_hash(m["cohort"]),
                 m["populationRevision"],_hash(value["pin"]),"count",scope["receipt"],"utc-count-"+_hash(w["cadence"]),
                 end-start,alignment,None)


def _schema(db):
    _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported watch journal.")
    actual=dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    _require(actual=={"watch_rules":DDL_RULE,"watch_steps":DDL_EVENTS},"Unsupported watch schema.")


def _decode(row):
    receipt,attempt,raw,digest=row
    _hex(receipt);_hex(attempt)
    value=json.loads(raw)
    _require(_hash(value)==digest,"Damaged watch record.")
    return receipt,attempt,value


def _rules(db,owner,scope):
    _schema(db)
    rows=db.execute("""SELECT receipt,attempt,CASE WHEN length(CAST(body AS BLOB))<=16384 THEN body END,digest FROM watch_rules
      WHERE workspace=? AND product=? AND case_id=? ORDER BY rowid DESC LIMIT 21""",
      (owner.workspace_binding,scope["product"],scope["case_id"])).fetchall()
    _require(len(rows)<=20,"Rule history capacity requires review.")
    result=[_decode(row) for row in rows]
    for receipt,_,body in result:
        _require(body["workspace"]==owner.workspace_binding and body["scope"]["product"]==scope["product"]
                 and body["scope"]["case_id"]==scope["case_id"] and body["rule"]["id"]==receipt,"Wrong rule identity.")
    return result


def _rule(body):
    value=body["rule"]
    return Rule(**{**value,"basis":Basis(**value["basis"])})


def _watch(data):
    return Watch(**{**data,"events":tuple(Event(**row) for row in data["events"])})


def _steps(db,rule_id,rule):
    rows=db.execute("""SELECT receipt,attempt,CASE WHEN length(CAST(body AS BLOB))<=524288 THEN body END,digest FROM watch_steps WHERE rule_id=?
      ORDER BY rowid LIMIT ?""",(rule_id,MAX_STEPS+1)).fetchall()
    _require(len(rows)<=MAX_STEPS,"Watch history capacity requires review.")
    result=[_decode(row) for row in rows]
    head=rule_id
    watch=Watch(rule.fingerprint);suspended=False
    for receipt,_,body in result:
        _require(body["rule_id"]==rule_id and body["previous"]==head and not suspended,"Damaged watch history.")
        next_watch=_watch(body["watch"])
        _require(next_watch.rule==rule.fingerprint and next_watch.events[:len(watch.events)]==watch.events,
                 "Watch history changed.")
        _require(body["kind"] in ("evaluate","suspend"),"Unsupported watch step.")
        if body["kind"]=="suspend":
            _require(next_watch==watch,"Suspension cannot change an episode.");suspended=True
        watch=next_watch;head=receipt
    return result,watch,suspended


def _live(owner,scope,body):
    try:
        anchor=_measurement(owner,scope,body["anchor"])
        return (body["scope"]==scope and _approval(owner,scope)==body["approval"] and
                _basis(owner,scope,anchor,_rule(body).basis.alignment)==_rule(body).basis)
    except (KeyError,ValueError,TypeError,LookupError,OSError,sqlite3.Error):return False


def _latest(db,owner,scope):
    rules=_rules(db,owner,scope)
    if not rules:return None,False
    record=rules[0]
    if record[2]["scope"]!=scope:return None,True
    return (record,_steps(db,record[0],_rule(record[2]))),len(rules)>1


def _proposal(owner,scope,data,latest):
    anchor=_measurement(owner,scope,data["observation_id"])
    approval=_approval(owner,scope)
    for key in ("threshold","reset"):
        _require(type(data[key]) is int and 0<=data[key]<=10**12,"Record whole nonnegative counts.")
    reason=data["reason"]
    _require(type(reason) is str and 1<=len(reason.strip())<=500 and "\0" not in reason,"Record why this rule needs review.")
    if latest:
        old,(_,_,suspended)=latest
        _require(suspended or not _live(owner,scope,old[2]),"Suspend the earlier active rule before replacing it.")
    prior=latest[0][0] if latest else ""
    identity=_hash([scope,approval,data["observation_id"],data["open_op"],data["threshold"],data["reset_op"],data["reset"],reason.strip(),prior])[:32]
    rule=Rule(identity,_basis(owner,scope,anchor,_epoch(anchor["measurement"]["window"]["start"])),approval,approval,
              data["open_op"],data["threshold"],data["reset_op"],data["reset"])
    body={"workspace":owner.workspace_binding,"scope":scope,"approval":approval,"anchor":data["observation_id"],
          "citation":{k:anchor["pin"][k] for k in ("reference","start_line","end_line")},"reason":reason.strip(),"rule":asdict(rule),
          "metric":anchor["measurement"]["metric"],"definition":anchor["measurement"]["definition"],
          "cohort":anchor["measurement"]["cohort"],"cadence":anchor["measurement"]["window"]["cadence"]}
    return body,_hash([owner.session,body])


def _view(owner,scope,latest,historical=False):
    if latest is None:return {"state":"measurement_watch","rule":None,"historical":historical}
    (receipt,_,body),(steps,watch,suspended)=latest
    return {"state":"measurement_watch","rule":{**body,"receipt":receipt,
              "status":"suspended" if suspended else "active" if _live(owner,scope,body) else "review_required",
              "watch":asdict(watch),"steps":[{"receipt":entry[0],"kind":entry[2]["kind"],"status":entry[2]["status"],
                  "observation_id":entry[2].get("observation_id")} for entry in steps]},"historical":historical}


def action(owner,operation,data):
    if operation not in OPERATIONS or not isinstance(owner,ApprovalOwner):return dict(UNAVAILABLE)
    try:
        fields=_SCOPE|({"rule_id","choice","attempt"} if operation=="suspend_measurement_watch" else
            {"rule_id","observation_id","complete","choice","attempt"} if operation=="evaluate_measurement_watch" else
            RULE_FIELDS|({"choice","attempt","review_digest"} if operation=="retain_measurement_watch" else set())
            if operation in {"review_measurement_watch","retain_measurement_watch"} else set())
        _exact(data,fields);scope=_scope(owner,data);path=_private_file(owner.root,FILE)
        if not path.exists():
            if operation=="read_measurement_watch":return _view(owner,scope,None)
            if operation=="review_measurement_watch":
                body,digest=_proposal(owner,scope,data,None)
                return {"state":"measurement_watch_review","review_digest":digest,"rule":body}
            if operation!="retain_measurement_watch":return dict(UNAVAILABLE)
            body,digest=_proposal(owner,scope,data,None)
            _require(data["choice"]=="retain_watch" and data["review_digest"]==digest,"Review the exact watch first.")
            _hex(data["attempt"])
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):pass
            with closing(owner._open(path)) as db:
                db.execute("BEGIN IMMEDIATE");db.execute(DDL_RULE);db.execute(DDL_EVENTS);db.execute("PRAGMA user_version=1");db.commit()
        if operation in {"read_measurement_watch","review_measurement_watch"}:
            with closing(owner._open(path,read_only=True)) as db:
                latest,historical=_latest(db,owner,scope)
                if operation=="read_measurement_watch":return _view(owner,scope,latest,historical)
                body,digest=_proposal(owner,scope,data,latest)
                return {"state":"measurement_watch_review","review_digest":digest,"rule":body}
        with closing(owner._open(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                latest,historical=_latest(db,owner,scope)
                attempt=_hex(data["attempt"])
                if operation=="retain_measurement_watch":
                    prior=db.execute("SELECT receipt,attempt,CASE WHEN length(CAST(body AS BLOB))<=16384 THEN body END,digest FROM watch_rules WHERE attempt=?",(attempt,)).fetchone()
                    if prior:
                        receipt,_,body=_decode(prior)
                        _require(latest is not None and latest[0][0]==receipt and _live(owner,scope,body)
                          and data["choice"]=="retain_watch" and data["review_digest"]==_hash([owner.session,body])
                          and data["observation_id"]==body["anchor"] and data["reason"].strip()==body["reason"]
                          and all(data[k]==body["rule"][k] for k in ("open_op","threshold","reset_op","reset")),
                          "Watch attempt no longer applicable.")
                    else:
                        body,digest=_proposal(owner,scope,data,latest)
                        _require(data["choice"]=="retain_watch" and data["review_digest"]==digest and
                                 len(_rules(db,owner,scope))<20,"Review the exact watch first.")
                        receipt=body["rule"]["id"]
                        db.execute("INSERT INTO watch_rules VALUES (?,?,?,?,?,?,?)",
                            (receipt,attempt,owner.workspace_binding,scope["product"],scope["case_id"],_canonical(body),_hash(body)))
                    db.commit()
                    return {"state":"watch_retained","receipt":receipt}
                _require(latest is not None and latest[0][0]==_hex(data["rule_id"]),"Exact current rule required.")
                (receipt,_,body),(steps,watch,suspended)=latest
                prior=next((row for row in steps if row[1]==attempt),None)
                if prior:
                    expected={"kind":"suspend"} if operation=="suspend_measurement_watch" else {"kind":"evaluate","observation_id":data["observation_id"],"complete":data["complete"]}
                    _require(data["choice"]==("suspend_watch" if operation=="suspend_measurement_watch" else "evaluate_observation")
                             and all(prior[2].get(k)==v for k,v in expected.items()),"Attempt changed.")
                    db.rollback();return {"state":"watch_step","status":prior[2]["status"],"receipt":prior[0]}
                _require(not suspended and len(steps)<MAX_STEPS,"Watch is suspended or history is full.")
                step={"rule_id":receipt,"previous":steps[-1][0] if steps else receipt}
                if operation=="suspend_measurement_watch":
                    _require(data["choice"]=="suspend_watch","Explicit suspension required.")
                    step.update(kind="suspend",status="suspended",watch=asdict(watch))
                else:
                    _require(data["choice"]=="evaluate_observation" and type(data["complete"]) is bool and
                             _live(owner,scope,body),"Review the current rule and exact observation.")
                    item=_measurement(owner,scope,data["observation_id"]);m=item["measurement"];w=m["window"]
                    rule=_rule(body);basis=_basis(owner,scope,item,rule.basis.alignment)
                    recorded=datetime.fromisoformat(item["recorded_at"])
                    now=(owner.clock or (lambda:datetime.now(timezone.utc)))()
                    aggregate=Aggregate(basis,_epoch(w["start"]),_epoch(w["end"]),int(recorded.timestamp()),
                        data["complete"],m["suppressed"],m["numerator"],m["denominator"],_hash(item))
                    result=evaluate(watch,rule,aggregate,now=int(now.timestamp()),enabled=True,
                                    approved=lambda r:r==rule,permitted=lambda a:a==aggregate)
                    if result["watch"]==watch:
                        db.rollback();return {"state":"watch_step","status":result["status"],"receipt":None}
                    _require(_live(owner,scope,body) and _measurement(owner,scope,data["observation_id"])==item,"Scope changed.")
                    step.update(kind="evaluate",observation_id=data["observation_id"],complete=data["complete"],
                                status=result["status"],watch=asdict(result["watch"]))
                step_receipt=uuid4().hex
                db.execute("INSERT INTO watch_steps VALUES (?,?,?,?,?)",(step_receipt,attempt,receipt,_canonical(step),_hash(step)))
                db.commit();return {"state":"watch_step","status":step["status"],"receipt":step_receipt}
            except BaseException:
                db.rollback();raise
    except (KeyError,ValueError,TypeError,LookupError,OSError,sqlite3.Error,AttributeError):
        return dict(UNAVAILABLE)


def current_open_watch(owner):
    """Only today's exact current selected case; never a background scan."""
    try:
        if not isinstance(owner,ApprovalOwner) or not _private_file(owner.root,FILE).exists():return None
        current=draft(owner.root,"read_draft",None)["record"]
        if not current["receipt"]:return None
        scope={**{k:current[k] for k in ("product","draft","revision","receipt")},"case_id":current["body"]["active_case"]}
        rule=action(owner,"read_measurement_watch",scope).get("rule")
        if not rule or rule["status"]!="active" or not rule["watch"]["active"]:return None
        return {"metric":rule["metric"],"operator":rule["rule"]["open_op"],"threshold":rule["rule"]["threshold"],
                "reason":rule["reason"],"episode":rule["watch"]["active"]}
    except (KeyError,TypeError,ValueError,LookupError,OSError,sqlite3.Error):
        return None
