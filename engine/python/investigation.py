"""Manual investigation handoff from exactly one saved draft case."""
from contextlib import closing
from hashlib import sha256
import json
import os
import re
import stat
from pathlib import Path
import sqlite3
from time import time_ns

if __package__:
    from .context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from .draft_store import DraftStore, _readonly, _validated_body, _id
    from .local_jobs import JobUnavailable, LocalJobs, _SCHEMA, _MAX_BYTES, _body
else:
    from context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from draft_store import DraftStore, _readonly, _validated_body, _id
    from local_jobs import JobUnavailable, LocalJobs, _SCHEMA, _MAX_BYTES, _body

QUESTION = ("Find the most consequential gap in this case and name one behavior that should stay unchanged. "
            "If there is no gap, say so. Treat the draft as context, not approval.")
MAX_MANUAL = 12000
STORE = "investigation-jobs-v1.sqlite3"


def _file(workspace, name):
    file = Path(workspace) / name
    if file.is_symlink() or (file.exists() and not file.is_file()):
        raise OSError("The local store is unavailable.")
    return file


def _selection(value):
    return (isinstance(value, dict) and value.keys() == {"case", "draft", "product", "revision"}
            and type(value["revision"]) is int and 1 <= value["revision"] < (1 << 63)
            and all(isinstance(value[key], str) and len(value[key]) == 32
                    and all(c in "0123456789abcdef" for c in value[key])
                    for key in ("case", "draft", "product")))


def _packet(live,value):
    case = next((case for case in live["body"]["cases"] if case["id"] == value["case"]), None)
    if case is None or not case["condition"].strip() or not case["name"].strip():
        return {"state": "incomplete"}
    scope = Scope(value["product"], value["case"], str(value["revision"]))
    ref = f'draft:{value["draft"]}:{value["revision"]}#text'
    outcome = case["outcome"] if case["outcome"] is not None else "Not decided."
    wording = (f'Draft: {live["body"]["title"]}\nCase: {case["name"]}\n'
               f'When: {case["condition"]}\nExpected: {outcome}')
    rows = (Line("saved-case", scope.product, scope.cohort, scope.revision, "case", wording, (ref,)),
            Line("question", scope.product, scope.cohort, scope.revision, "open-question", QUESTION))
    wire = assemble(scope, ("saved-case", "question"), (), rows, frozenset({("saved-case", ref)}), MAX_MANUAL)
    digest = json.loads(wire)["digest"]
    packet = markdown_view(wire)
    if len(packet.encode("utf-8")) > MAX_MANUAL:
        return {"state": "too_large"}
    return {"state":"prepared","case":case["name"],"question":QUESTION,"packet":packet,"revision":value["revision"],"digest":digest}


def prepare(workspace, value):
    if not _selection(value):
        return {"state": "invalid"}
    try:
        path = _file(workspace, "drafts-v1.sqlite3")
        if not path.is_file():
            return {"state": "conflict"}
        with closing(DraftStore(path)) as draft:
            live = draft.read(value["product"], value["draft"])
        if live is None or live["revision"] != value["revision"]:
            return {"state": "conflict"}
        assembled=_packet(live,value)
        if assembled["state"]!="prepared":
            return assembled
        digest=assembled["digest"]
        # The description retains exact saved-case provenance and digest, not
        # a second copy of the private draft or a payload runnable by an agent.
        body = {"selection": value, "question": QUESTION, "packet_digest": digest, "destination": "manual"}
        ident = f"investigation-{digest}"
        with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
            jobs=LocalJobs(db)
            existing=jobs.describe(ident)
            if existing is not None and existing["state"]=="cancelled":
                return {"state":"unavailable"}
            receipt = jobs.enqueue(ident, body)
        return {"state":"prepared","id":ident,"receipt":receipt,"packet":assembled["packet"],
                "case":assembled["case"],"question":QUESTION,"revision":value["revision"]}
    except PacketBudget:
        return {"state": "too_large"}
    except (PacketUnavailable, JobUnavailable, OSError, sqlite3.Error, TypeError, ValueError):
        return {"state": "unavailable"}


def pending(workspace,value):
    """Read the ordinary owner's unsent, unclaimed local packets without enqueue."""
    unavailable={"state":"unavailable"}
    try:
        detail=value.get("scope")=="pending-investigation"
        keys={"scope","request","product","draft","revision","case","receipt"}
        if detail:keys.add("id")
        if (value.keys()!=keys or value["scope"] not in ("pending-investigations","pending-investigation")
                or not _selection({k:value[k] for k in ("product","draft","revision","case")})
                or _id(value["receipt"])!=value["receipt"] or
                (detail and (not isinstance(value["id"],str) or not re.fullmatch(r"investigation-[0-9a-f]{64}",value["id"])))):
            return unavailable
        root=Path(workspace);info=root.stat()
        if info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700:
            return unavailable
        draft_path=_file(root,"drafts-v1.sqlite3");job_path=_file(root,STORE)
        scope={k:value[k] for k in ("product","draft","revision","case","receipt")}
        def snapshot():
            with closing(_readonly(draft_path)) as draft:
                if draft.execute("PRAGMA user_version").fetchone()!=(1,):
                    raise JobUnavailable("Unsupported draft source.")
                current=draft.execute("""SELECT r.revision,r.receipt,r.body FROM draft_workspace w
                    JOIN draft_heads h ON h.product=w.product AND h.draft=w.draft
                    JOIN draft_revisions r ON r.product=h.product AND r.draft=h.draft AND r.revision=h.revision
                    WHERE w.slot=1 AND w.product=? AND w.draft=? AND length(CAST(r.body AS BLOB))<=262144""",
                    (scope["product"],scope["draft"])).fetchone()
                if current is None or current[:2]!=(scope["revision"],scope["receipt"]):
                    raise JobUnavailable("Visible saved draft changed.")
                current_body=_validated_body(json.loads(current[2]))
                if current_body["active_case"]!=scope["case"]:
                    raise JobUnavailable("Visible saved case changed.")
                if not job_path.exists():
                    return current,[],False,None
                file=job_path.lstat()
                if (not stat.S_ISREG(file.st_mode) or file.st_uid!=os.geteuid() or
                        stat.S_IMODE(file.st_mode) not in (0o600,0o644) or file.st_nlink!=1):
                    raise JobUnavailable("Untrusted local job journal.")
                with closing(_readonly(job_path)) as jobs:
                    tables=dict(jobs.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))
                    if jobs.execute("PRAGMA user_version").fetchone()!=(1,) or tables!=dict(zip(("jobs","results"),_SCHEMA,strict=True)):
                        raise JobUnavailable("Unsupported pending journal schema.")
                    # Never expose an invalid/unknown pending descriptor as an
                    # empty case. Bound JSON parsing before looking at scope.
                    if jobs.execute("""SELECT 1 FROM jobs WHERE state='pending' AND
                      (typeof(body)!='text' OR length(CAST(body AS BLOB))>? OR NOT json_valid(body)) LIMIT 1""",
                      (_MAX_BYTES,)).fetchone():
                        raise JobUnavailable("Pending descriptor is unavailable.")
                    if jobs.execute("""SELECT 1 FROM jobs WHERE state='pending' AND
                        (json_type(body)!='object' OR COALESCE(json_type(body,'$.selection'),'')!='object'
                         OR COALESCE(json_type(body,'$.selection.product'),'')!='text'
                         OR COALESCE(json_type(body,'$.selection.draft'),'')!='text'
                         OR COALESCE(json_type(body,'$.selection.case'),'')!='text'
                         OR COALESCE(json_type(body,'$.selection.revision'),'')!='integer') LIMIT 1""").fetchone():
                        raise JobUnavailable("Pending descriptor scope is unavailable.")
                    columns="""SELECT j.id,j.body,j.digest,j.ready,j.fence,j.expires,
                        EXISTS(SELECT 1 FROM results r WHERE r.job=j.id) FROM jobs j
                        WHERE j.state='pending' AND json_extract(j.body,'$.selection.product')=?
                        AND json_extract(j.body,'$.selection.draft')=? AND json_extract(j.body,'$.selection.case')=?"""
                    params=(scope["product"],scope["draft"],scope["case"])
                    if detail:
                        selected=jobs.execute(columns+" AND j.id=? LIMIT 2",(*params,value["id"])).fetchall()
                    else:
                        selected=jobs.execute(columns+" ORDER BY json_extract(j.body,'$.selection.revision') DESC,j.ready DESC,j.id LIMIT 21",params).fetchall()
                    if detail and len(selected)!=1:
                        raise JobUnavailable("Exact pending descriptor unavailable.")
                    rows=[];fingerprint=[]
                    for ident,raw,digest,ready,fence,expires,result in selected[:20]:
                        body=json.loads(raw)
                        selection=body.get("selection") if isinstance(body,dict) else None
                        if (not isinstance(body,dict) or set(body)!={"selection","question","packet_digest","destination"}
                                or not _selection(selection) or any(selection[k]!=scope[k] for k in ("product","draft","case"))
                                or selection["revision"]>scope["revision"] or body["question"]!=QUESTION or body["destination"]!="manual"
                                or not isinstance(body["packet_digest"],str) or not re.fullmatch(r"[0-9a-f]{64}",body["packet_digest"])
                                or ident!="investigation-"+body["packet_digest"] or _body(body)!=raw or sha256(raw.encode("ascii")).hexdigest()!=digest
                                or type(ready) is not int or ready<0 or type(fence) is not int or fence!=0 or expires is not None or result!=0):
                            raise JobUnavailable("Pending descriptor failed its exact integrity check.")
                        historical=draft.execute("""SELECT receipt,body FROM draft_revisions
                            WHERE product=? AND draft=? AND revision=? AND length(CAST(body AS BLOB))<=262144""",
                            (selection["product"],selection["draft"],selection["revision"])).fetchone()
                        if historical is None:
                            raise JobUnavailable("Exact pending draft revision unavailable.")
                        _id(historical[0])
                        saved_body=_validated_body(json.loads(historical[1]))
                        packet=_packet({"body":saved_body},selection)
                        if packet.get("state")!="prepared" or packet["digest"]!=body["packet_digest"]:
                            raise JobUnavailable("Retained packet no longer matches its saved description.")
                        row={"id":ident,"receipt":digest,"revision":selection["revision"],"case":packet["case"],
                             "state":"current" if selection["revision"]==scope["revision"] else "historical"}
                        if detail:row.update(packet=packet["packet"],question=QUESTION,packet_sha256=sha256(packet["packet"].encode("utf-8")).hexdigest())
                        rows.append(row);fingerprint.append((ident,raw,digest,ready,historical))
                    return current,rows,len(selected)>20,fingerprint
        first=snapshot()
        if snapshot()!=first:return unavailable
        if detail and not first[1]:return unavailable
        result={"state":"pending_investigation" if detail else "pending_investigations",
                "request":value["request"],"binding":scope,"partial":first[2]}
        return {**result,"packet":first[1][0]} if detail else {**result,"rows":first[1]}
    except (PacketBudget,PacketUnavailable,JobUnavailable,OSError,sqlite3.Error,TypeError,ValueError,KeyError,AttributeError):
        return unavailable


def exercise(workspace):
    """Synthetic receipt replay, never reachable through the renderer."""
    path = _file(workspace, "drafts-v1.sqlite3")
    with closing(DraftStore(path)) as draft:
        record = draft.initial()
    selection = {"case": record["body"]["active_case"], "draft": record["draft"],
                 "product": record["product"], "revision": record["revision"]}
    initial = prepare(workspace, selection)
    repeated = prepare(workspace, selection)
    if initial.get("state") != "prepared" or initial != repeated:
        return {"state": "unavailable"}
    now = [time_ns() // 1_000_000 + 1]
    ident = initial["id"]
    with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
        jobs = LocalJobs(db, lambda: now[0])
        lease = jobs.claim(ident, 10)
        if lease is None:
            return {"state": "unavailable"}
        now[0] += 10
    with closing(sqlite3.connect(_file(workspace, STORE), isolation_level=None)) as db:
        jobs = LocalJobs(db, lambda: now[0])
        reclaimed = jobs.claim(ident, 10)
        if reclaimed is None:
            return {"state": "unavailable"}
        try:
            jobs.complete(lease, {"finding": "Old disconnected result"})
            return {"state": "unavailable"}
        except JobUnavailable:
            pass
        receipt = jobs.complete(reclaimed, {"finding": "No finding"})
        refused = 0
        for _ in range(2):
            try:
                jobs.complete(reclaimed, {"finding": "No finding"})
            except JobUnavailable:
                refused += 1
        result = jobs.recover(ident)
    with closing(DraftStore(path)) as draft:
        unchanged = draft.initial() == record
    return {"state": "investigation_fixture", "same_id": initial == repeated,
            "local_receipt": bool(result and result["receipt"] == receipt),
            "replay_refused": refused == 2, "unchanged": unchanged,
            "scope": "This preview has not been sent" in initial["packet"]}
