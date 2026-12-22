"""Exact owner-local saved-case search projection, not a product catalogue.

Only the current bounded draft head is searched. Names remain draft text;
matching approved preceding-name aliases come from the existing indexed
owner-reviewed alias operation. No free-text condition is a cohort identity.
"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import unicodedata

if __package__:
    from .approval_owner import ApprovalOwner
    from .draft_api import action as draft_action
    from .draft_store import _readonly
    from .evidence_api import _private_file, _existing_product
    from .local_case_alias import action as aliases
    from .local_approval_store import _exact, _require, _hex
    from .product_case_understanding import read_product_cases
else:
    from approval_owner import ApprovalOwner
    from draft_api import action as draft_action
    from draft_store import _readonly
    from evidence_api import _private_file, _existing_product
    from local_case_alias import action as aliases
    from local_approval_store import _exact, _require, _hex
    from product_case_understanding import read_product_cases

UNAVAILABLE = {"state":"unavailable"}
BINDING = ("product","draft","revision","receipt")


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()


def _snapshot(owner,product):
    path=_private_file(owner.root,"drafts-v1.sqlite3")
    _require(_existing_product(path)==product,"Wrong product.")
    with closing(_readonly(path)) as db:
        _require(db.execute("PRAGMA user_version").fetchone()==(1,),"Unsupported draft schema.")
        draft=db.execute("SELECT draft FROM draft_workspace WHERE slot=1 AND product=?",(product,)).fetchone()[0]
        head=db.execute("SELECT revision FROM draft_heads WHERE product=? AND draft=?",(product,draft)).fetchone()
    request={"product":product,"draft":draft,"mode":"latest_saved"}
    saved=draft_action(owner.root,"read_draft",request)
    if head is None:
        _require(saved.get("state")!="draft","Draft changed.")
        return request,None
    _require(saved.get("state")=="draft" and saved["record"]["revision"]==head[0],"Draft changed or unavailable.")
    return request,saved["record"]


def browse(owner,value):
    try:
        _require(isinstance(owner,ApprovalOwner),"Authenticated desktop owner required.")
        _exact(value,("scope","request","product","query"))
        product=_hex(value["product"]);query=value["query"]
        _require(isinstance(query,str) and len(query)<=160 and "\0" not in query,"Bounded search required.")
        request,record=_snapshot(owner,product)
        if record is None:
            _require(_snapshot(owner,product)==(request,record),"Draft changed.")
            rows=[];binding=None;partial=False
        else:
            binding={k:record[k] for k in BINDING}
            def read_aliases():
                if not query.strip():return {"state":"case_alias_matches","rows":[],"ambiguous":False}
                return aliases(owner,"read_case_aliases",{**binding,"query":query})
            matches=read_aliases()
            partial=matches.get("state")!="case_alias_matches"
            matched={}
            if not partial:
                for row in matches["rows"]:
                    _require(row["case_id"] not in matched,"Duplicate alias identity.")
                    matched[row["case_id"]]=row
            term=" ".join(unicodedata.normalize("NFC",query).casefold().split())
            rows=[];seen=set()
            for case in record["body"]["cases"]:
                match=matched.get(case["id"])
                _require(match is None or match["current_name"]==case["name"],"Alias case changed.")
                seen.add(case["id"])
                name=" ".join(unicodedata.normalize("NFC",case["name"]).casefold().split())
                if not term or term in name or match:
                    rows.append({"id":case["id"],"name":case["name"],"alias":match["alias"] if match else None})
            _require(set(matched)<=seen and len(seen)==len(record["body"]["cases"])<=50,"Invalid bounded draft IDs.")
            _require(read_aliases()==matches and _snapshot(owner,product)==(request,record),"Search scope changed.")
        exact={"product":product,"binding":binding,"rows":rows,"query":query,"partial":partial}
        return {"state":"saved_case_browse","request":value["request"],"snapshot":digest({"workspace":owner.workspace_binding,"session":owner.session,**exact}),**exact}
    except (OSError,sqlite3.Error,ValueError,TypeError,LookupError):return dict(UNAVAILABLE)


def detail(owner,value):
    try:
        _require(isinstance(owner,ApprovalOwner),"Authenticated desktop owner required.")
        _exact(value,("scope","request",*BINDING,"case_id"))
        binding={k:value[k] for k in BINDING};case_id=_hex(value["case_id"])
        selected=draft_action(owner.root,"read_draft",{**binding,"case_id":case_id})
        _require(selected.get("state")=="saved_case","Current exact saved case unavailable.")
        reviewed=read_product_cases(owner.root,value["request"],owner,case_id=case_id)
        _require(reviewed.get("state")=="case_understanding" and reviewed["product"]==binding["product"]
                 and len(reviewed["rows"])==1 and reviewed["rows"][0]["case_id"]==case_id,
                 "Exact reviewed case unavailable.")
        _require(draft_action(owner.root,"read_draft",{**binding,"case_id":case_id})==selected
                 and read_product_cases(owner.root,value["request"],owner,case_id=case_id)==reviewed,
                 "Saved case or reviewed evidence changed.")
        return {"state":"saved_case_detail","request":value["request"],"binding":binding,
                "case":selected["record"]["case"],"review":reviewed["rows"][0]}
    except (OSError,sqlite3.Error,ValueError,TypeError,LookupError):return dict(UNAVAILABLE)
