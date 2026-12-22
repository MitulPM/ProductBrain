"""Explicit authenticated owner observations; never a scanner, grant, or approval."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3
import os

if __package__:
    from .local_correction_deferral import _request, _connection
    from .local_approval_store import _digest, _hex
    from .evidence_api import _private_file
    from .evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from .draft_store import _readonly
else:
    from local_correction_deferral import _request, _connection
    from local_approval_store import _digest, _hex
    from evidence_api import _private_file
    from evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from draft_store import _readonly

_FILE = "owner-attention-observations-v1.sqlite3"
_MAX = 64
_UNAVAILABLE = {"state":"unavailable"}


def _text(value, limit):
    if type(value) is not str or not value.strip() or len(value)>limit or "\x00" in value:
        raise ValueError("Invalid owner observation.")
    return value.strip()


def _passage(owner, scope, reference):
    with closing(_readonly(_private_file(owner.root,"evidence-v1.sqlite3"))) as db:
        evidence=EvidenceReader(db)
        if not 0 < evidence.byte_length(scope[1],reference) <= 4096:
            raise ValueError("Source unavailable.")
        item=evidence.passage(scope[1],reference)
        return {"reference":reference,"source":item["source_id"],"caption":item["caption"],
                "text":item["raw"].decode("utf-8"),"digest":sha256(item["raw"]).hexdigest(),
                "prior":evidence.prior_of(scope[1],reference)}


def _rows(db, scope):
    rows=db.execute("SELECT attempt,body,receipt FROM observations WHERE scope=? ORDER BY seq LIMIT ?",(_digest(scope),_MAX+1)).fetchall()
    if len(rows)>_MAX:
        raise ValueError("Observation bound exceeded.")
    events=[]
    for attempt,body,receipt in rows:
        item=json.loads(body)
        if _digest({"scope":scope,"attempt":attempt,"body":item})!=receipt:
            raise ValueError("Observation receipt unavailable.")
        events.append((attempt,item,receipt))
    return events


def _groups(events):
    groups={}
    for attempt,item,receipt in events:
        cause=item["cause"]
        if item["kind"]=="observe":
            if cause not in groups:
                groups[cause]={"cause":cause,"question":item["question"],"source":item["source"],
                    "reference":item["reference"],"category":item["category"],"generation":1,"observations":0,"deferred":False}
            group=groups[cause]
            if group["reference"]!=item["reference"] or group["question"]!=item["question"] or group["category"]!=item["category"]:
                raise ValueError("Stale observation.")
            group["observations"]+=1
        elif item["kind"]=="defer":
            group=groups[cause]
            group.update(deferred=True,earlier_deferral={"generation":group["generation"],"receipt":receipt,"recorded":item["recorded"],"reason":item["reason"]})
        elif item["kind"]=="classify":
            group=groups[cause]
            if group["reference"]!=item["old_reference"]:
                raise ValueError("Stale review.")
            group.update(reference=item["reference"],last_review={
                "classification":item["classification"],"reason":item["reason"],"old_reference":item["old_reference"],
                "reference":item["reference"],"receipt":receipt})
            if item["classification"]=="material":
                group.update(generation=group["generation"]+1,question=item["question"],deferred=False)
        else:
            raise ValueError("Unknown observation.")
    return groups


def _prepare(owner,scope,events,command):
    groups=_groups(events)
    if type(command) is not dict:
        raise ValueError("Missing command.")
    kind=command.get("kind")
    if kind=="observe" and set(command)=={"kind","reference","question","category"}:
        quote=_passage(owner,scope,command["reference"])
        question=_text(command["question"],240)
        category=command["category"]
        if category not in ("question","blocker"):
            raise ValueError("Owner category required.")
        cause=_digest({"scope":scope,"source":quote["source"],"question":question,"category":category})
        row=groups.get(cause)
        if row is not None and row["reference"]!=quote["reference"]:
            raise ValueError("Review changed source before recording.")
        # Match same revised question by current stable scope/source, rather
        # than creating a fresh cause just because the owner revised wording.
        matches=[g for g in groups.values() if g["source"]==quote["source"] and g["question"]==question and g["category"]==category]
        if matches:
            if len(matches)!=1 or matches[0]["reference"]!=quote["reference"]:
                raise ValueError("Ambiguous cause.")
            cause=matches[0]["cause"]
        return {"kind":kind,"cause":cause,"source":quote["source"],"reference":quote["reference"],"question":question,"category":category}, [quote]
    if kind not in ("defer","classify","inspect"):
        raise ValueError("Unknown command.")
    group=groups[_hex(command["cause"],64)]
    prior=_passage(owner,scope,group["reference"])
    if prior["source"]!=group["source"]:
        raise ValueError("Wrong source.")
    common={"kind":kind,"cause":group["cause"],"generation":group["generation"],"old_reference":group["reference"]}
    if kind=="inspect" and set(command)=={"kind","cause"}:
        refs=[prior]
        if group.get("last_review"):
            refs.insert(0,_passage(owner,scope,group["last_review"]["old_reference"]))
        return common,refs
    if kind=="defer" and set(command)=={"kind","cause","reason"} and not group["deferred"]:
        return {**common,"reason":_text(command["reason"],240)},[prior]
    if kind=="classify" and set(command)=={"kind","cause","reference","classification","reason","question"}:
        current=_passage(owner,scope,command["reference"])
        if current["prior"]!=prior["reference"] or current["source"]!=prior["source"]:
            raise ValueError("Only exact linked successor may be reviewed.")
        classification=command["classification"]
        if classification not in ("material","formatting"):
            raise ValueError("Owner classification required.")
        question=_text(command["question"],240)
        if classification=="formatting" and question!=group["question"]:
            raise ValueError("Formatting cannot change question.")
        return {**common,"classification":classification,"reason":_text(command["reason"],240),
            "reference":current["reference"],"question":question},[prior,current]
    raise ValueError("Invalid or stale command.")


def action(owner,value):
    """Read, prepare or explicitly commit. Authenticated owner dispatcher only."""
    try:
        request=_request(owner)
        if request is None or type(value) is not dict:
            return dict(_UNAVAILABLE)
        # Exact active case and draft only; no authority claimed by renderer.
        scope=(owner.workspace_binding,request["product"],request["draft"],_hex(request["case_id"]))
        path=_private_file(owner.root,_FILE)
        kind=value.get("action")
        if kind not in ("read","preview","commit"):
            return dict(_UNAVAILABLE)
        def initialize(db):
            db.execute("CREATE TABLE observations(seq INTEGER PRIMARY KEY,scope TEXT NOT NULL,attempt TEXT NOT NULL,body TEXT NOT NULL,receipt TEXT NOT NULL, UNIQUE(scope,attempt))")
            db.execute("PRAGMA user_version=1")
        with closing(_connection(path,read_only=True) if path.exists() else sqlite3.connect(":memory:")) as db:
            if not path.exists():
                initialize(db)
            if db.execute("PRAGMA user_version").fetchone()!=(1,):
                return dict(_UNAVAILABLE)
            events=_rows(db,scope)
        if kind=="read" and set(value)=={"action"}:
            groups=list(_groups(events).values())
            # Unknown source visibility never becomes an assertion of quiet.
            for group in groups:
                if _passage(owner,scope,group["reference"])["source"]!=group["source"]:
                    return dict(_UNAVAILABLE)
            result={"state":"observations","groups":groups,"coverage":"not_checked"}
            return result if len(json.dumps(result).encode("utf-8")) <= 200000 else dict(_UNAVAILABLE)
        if kind=="preview" and set(value)=={"action","command"}:
            row,quotes=_prepare(owner,scope,events,value["command"])
            return {"state":"observation_preview","row":row,"quotes":quotes,
                    "token":_digest({"scope":scope,"request":request,"session":owner.session,
                        "events":[e[2] for e in events],"row":row,"quotes":quotes})}
        if kind!="commit" or set(value)!={"action","command","token","attempt","choice"} or value["choice"]!="record_owner_observation":
            return dict(_UNAVAILABLE)
        attempt=_hex(value["attempt"])
        if any(e[0]==attempt for e in events):
            return {"state":"review_again"}
        preview=action(owner,{"action":"preview","command":value["command"]})
        if preview.get("state")!="observation_preview" or preview["token"]!=value["token"] or preview["row"]["kind"]=="inspect" or len(events)>=_MAX:
            return {"state":"review_again"}
        if _request(owner)!=request:
            return {"state":"review_again"}
        now=owner.clock() if owner.clock is not None else datetime.now(timezone.utc)
        if not isinstance(now,datetime) or now.tzinfo is None:
            return dict(_UNAVAILABLE)
        body={**preview["row"],"recorded":now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")}
        receipt=_digest({"scope":scope,"attempt":attempt,"body":body})
        create=not path.exists()
        if create:
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):
                pass
        with closing(_connection(path,read_only=False)) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if create:
                initialize(db)
            if _rows(db,scope)!=events:
                return {"state":"review_again"}
            db.execute("INSERT INTO observations(scope,attempt,body,receipt) VALUES (?,?,?,?)",
                (_digest(scope),attempt,json.dumps(body),receipt))
        return {"state":"recorded","receipt":receipt}
    except (AttributeError,KeyError,TypeError,ValueError,OSError,sqlite3.Error,DamagedRevision,InvalidLocator,MissingRevision):
        return dict(_UNAVAILABLE)
