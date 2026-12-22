"""Owner-reviewed local observations; no import, causal inference, or approval."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

if __package__:
    from .approval_owner import ApprovalOwner
    from .draft_api import action as draft
    from .draft_store import _readonly
    from .evidence_api import _private_file
    from .evidence_store import EvidenceReader, MAX_SOURCE
    from .local_approval_store import _exact, _hex, _require
else:
    from approval_owner import ApprovalOwner
    from draft_api import action as draft
    from draft_store import _readonly
    from evidence_api import _private_file
    from evidence_store import EvidenceReader, MAX_SOURCE
    from local_approval_store import _exact, _hex, _require

OPERATIONS={"read_local_measurements","prepare_local_measurement","retain_local_measurement","read_measurement_citation"}
_FILE="local-measurements-v1.sqlite3"
_SCOPE={"product","draft","revision","receipt","case_id"}
_TEXT={"label","metric","definition","cohort"}
_WINDOW={"start","end","zone","cadence"}
_FIELDS=_TEXT|{"unit","window","numerator","denominator","suppressed"}
_DDL="""CREATE TABLE measurements(receipt TEXT PRIMARY KEY, attempt TEXT NOT NULL UNIQUE,
workspace TEXT NOT NULL, product TEXT NOT NULL, case_id TEXT NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL)"""


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)


def _hash(value):
    return sha256(_canonical(value).encode("ascii")).hexdigest()


def _stamp(value):
    _require(type(value) is str and len(value)==24 and value.endswith("Z"),"Use UTC timestamps.")
    parsed=datetime.fromisoformat(value[:-1]+"+00:00")
    _require(parsed.isoformat(timespec="milliseconds").replace("+00:00","Z")==value,"Use exact UTC timestamps.")
    return parsed


def _observation(raw):
    _exact(raw,_FIELDS)
    for field in _TEXT:
        _require(type(raw[field]) is str and len(raw[field])<=300 and (field not in ("label","metric") or bool(raw[field].strip())) and "\0" not in raw[field],"Record an explicit label, metric, definition and cohort.")
    window=raw["window"]
    _exact(window,_WINDOW)
    for field in ("start","end"):
        _require(type(window[field]) is str,"Record an exact timestamp or leave unknown.")
        if window[field]:_stamp(window[field])
    if window["start"] and window["end"]:
        _require(_stamp(window["start"])<_stamp(window["end"]),"Use a nonempty window.")
    _require(type(window["zone"]) is str and len(window["zone"])<=64 and type(window["cadence"]) is str
             and len(window["cadence"])<=64,"Record reporting zone and cadence.")
    if window["zone"]:ZoneInfo(window["zone"])
    _require(raw["unit"] in ("percent","count") and type(raw["suppressed"]) is bool,"Select unit and availability.")
    for field in ("numerator","denominator"):
        n=raw[field]
        _require(n is None or (type(n) is int and 0<=n<=10**12),"Enter a nonnegative whole figure or leave unknown.")
    _require(not raw["suppressed"] or all(raw[k] is None for k in ("numerator","denominator")),"Suppressed figures must not be entered.")
    _require(raw["unit"]!="percent" or raw["numerator"] is None or raw["denominator"] is None
             or raw["numerator"]<=raw["denominator"],"The percentage numerator must not exceed its denominator.")
    return {**raw,"definitionRevision":_hash([raw["metric"],raw["definition"]]),
            "populationRevision":_hash(raw["cohort"])}


def _pin(owner,product,locator):
    _exact(locator,{"reference","start_line","end_line"})
    with closing(_readonly(_private_file(owner.root,"evidence-v1.sqlite3"))) as db:
        reader=EvidenceReader(db)
        ref=locator["reference"]
        size=reader.byte_length(product,ref)
        _require(type(size) is int and 0<size<=MAX_SOURCE,"Select a bounded retained source.")
        passage=reader.passage(product,ref,locator["start_line"],locator["end_line"])
        corrected=reader._has_table("explicit_evidence_revisions") and db.execute(
            "SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",(product,ref)).fetchone()
        raw=passage["raw"]
        _require(len(raw)<=16*1024,"Choose a shorter source passage.")
        return ({**locator,"source_id":passage["source_id"],"digest":sha256(raw).hexdigest()},
                raw.decode("utf-8","strict"),bool(corrected))


def _scope(owner,data):
    scope={key:data[key] for key in _SCOPE}
    _require(draft(owner.root,"read_draft",scope).get("state")=="saved_case","Review the exact current saved case.")
    return scope


def _load(row,owner,scope):
    receipt,attempt,body,digest=row
    _hex(receipt);_hex(attempt)
    value=json.loads(body)
    _require(_hash(value)==digest and value["scope"]["product"]==scope["product"]
             and value["scope"]["case_id"]==scope["case_id"]
             and value["workspace"]==owner.workspace_binding,"The recorded observation cannot be verified.")
    _require(_observation({k:value["measurement"][k] for k in _FIELDS})==value["measurement"],"Invalid stored observation.")
    return value


def _view(owner,scope,row):
    value=_load(row,owner,scope)
    pin=value["pin"]
    available=False
    try:
        live,_,corrected=_pin(owner,scope["product"],{key:pin[key] for key in ("reference","start_line","end_line")})
        available=live==pin and not corrected and value["scope"]==scope
    except (OSError,ValueError,LookupError,sqlite3.Error):
        pass
    return {"id":row[0],"measurement":value["measurement"],"citation":{k:pin[k] for k in ("reference","start_line","end_line")},
            "comparison_allowed":available,"recorded_at":value["recorded_at"]}


def action(owner,operation,data):
    unavailable={"state":"unavailable"}
    if operation not in OPERATIONS or not isinstance(owner,ApprovalOwner):
        return unavailable
    try:
        fields=_SCOPE|({"measurement","citation"} if operation in ("prepare_local_measurement","retain_local_measurement") else
                       {"observation_id"} if operation=="read_measurement_citation" else set())
        if operation=="retain_local_measurement":
            fields|={"choice","review_digest","attempt"}
        _exact(data,fields)
        scope=_scope(owner,data)
        path=_private_file(owner.root,_FILE)
        if operation in ("read_local_measurements","read_measurement_citation"):
            if not path.exists():
                return {"state":"local_measurements","rows":[]} if operation=="read_local_measurements" else unavailable
            with closing(owner._open(path,read_only=True)) as db:
                _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported journal.")
                where=(owner.workspace_binding,scope["product"],scope["case_id"])
                if operation=="read_measurement_citation":
                    row=db.execute("SELECT receipt,attempt,body,digest FROM measurements WHERE workspace=? AND product=? AND case_id=? AND receipt=?",(*where,_hex(data["observation_id"]))).fetchone()
                    if row is None:return unavailable
                    value=_load(row,owner,scope)
                    pin=value["pin"]
                    actual,quote,corrected=_pin(owner,scope["product"],{k:pin[k] for k in ("reference","start_line","end_line")})
                    _require(actual==pin,"Original passage changed.")
                    return {"state":"measurement_citation","id":row[0],"quote":quote,"citation":pin,"corrected":corrected}
                rows=db.execute("SELECT receipt,attempt,body,digest FROM measurements WHERE workspace=? AND product=? AND case_id=? ORDER BY rowid DESC LIMIT 21",where).fetchall()
            views=[_view(owner,scope,row) for row in rows[:20]]
            _require(_scope(owner,data)==scope,"The saved case changed.")
            return {"state":"local_measurements","rows":views,"more":len(rows)>20}
        observation=_observation(data["measurement"])
        pin,quote,corrected=_pin(owner,scope["product"],data["citation"])
        _require(not corrected,"Use the current exact source.")
        content={"scope":scope,"workspace":owner.workspace_binding,"measurement":observation,"pin":pin}
        review_digest=_hash([owner.session,content])
        if operation=="prepare_local_measurement":
            return {"state":"measurement_review","review_digest":review_digest,"measurement":observation,"quote":quote,"citation":data["citation"]}
        _require(data["choice"]=="retain_observation" and data["review_digest"]==review_digest,"Review the exact observation first.")
        attempt=_hex(data["attempt"])
        if not path.exists():
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):pass
        with closing(owner._open(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                _require(_scope(owner,data)==scope and _pin(owner,scope["product"],data["citation"])==(pin,quote,False),"The source or saved case changed.")
                version=db.execute("PRAGMA user_version").fetchone()[0]
                if version==0:
                    db.execute(_DDL);db.execute("PRAGMA user_version=1")
                _require(version in (0,1),"Unsupported journal.")
                prior=db.execute("SELECT receipt,attempt,body,digest FROM measurements WHERE attempt=?",(attempt,)).fetchone()
                if prior:
                    value=_load(prior,owner,scope)
                    _require({k:value[k] for k in content}==content,"This attempt is already bound.")
                    receipt=prior[0]
                else:
                    from secrets import token_hex
                    receipt=token_hex(16)
                    recorded=(owner.clock or (lambda:datetime.now(timezone.utc)))()
                    value={**content,"recorded_at":recorded.astimezone(timezone.utc).isoformat()}
                    db.execute("INSERT INTO measurements VALUES (?,?,?,?,?,?,?)",(receipt,attempt,owner.workspace_binding,scope["product"],scope["case_id"],_canonical(value),_hash(value)))
                db.commit()
            except BaseException:
                db.rollback();raise
        return {"state":"measurement_retained","id":receipt}
    except (LookupError,TypeError,ValueError,OSError,sqlite3.Error,ZoneInfoNotFoundError):
        return unavailable
