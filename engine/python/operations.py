"""Versioned local operation registry; authority never comes from a packet."""
from dataclasses import dataclass
import json
import re
from uuid import uuid4

MAX_BODY = 256 * 1024
_ID = re.compile(r"[a-z0-9][a-z0-9._:-]{0,127}\Z")
_REF = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")


@dataclass(frozen=True)
class Authority:
    # Constructed by the local grant resolver, not a deserialized request.
    workspace: str
    product: str
    principal: str
    rights: frozenset[str]
    expires: int


@dataclass(frozen=True)
class Operation:
    revision: int
    required: frozenset
    rights: frozenset
    response: frozenset
    max_payload: int
    idempotency: str
    error_codes: tuple = ("invalid", "denied", "unavailable", "oversized", "temporary")


OPERATIONS = {
    "context.read": Operation(1, frozenset({"reference"}), frozenset({"context:read"}),
                              frozenset({"reference","revision","passage","quote"}),
                              4096, "read_only"),
}


def advertised(*, compatible_only=False):
    return {name:entry.revision for name,entry in OPERATIONS.items()
            if not compatible_only or entry.revision == 1}


def schema_examples():
    return {
        "version":1,"operation":"context.read","id":"request-1","args":{"reference":"evidence-1#text"}
    }, {
        "reference":"evidence-1#text","revision":"revision-1","passage":"passage-1","quote":"Paid editor stays paid."
    }


def _error(code, request_id=None):
    return {"ok":False,"id":request_id,"error":{"code":code,"trace":uuid4().hex,"retryable":code=="temporary"}}


def invoke(value, authority, *, workspace, now, fetch, compatible_only=False):
    if not isinstance(value,dict) or value.keys() != {"version","operation","id","args"}:
        return _error("invalid")
    request_id = value["id"]
    if not isinstance(request_id,str) or not _ID.fullmatch(request_id):
        return _error("invalid")
    name,val = value["operation"], value["args"]
    operation = OPERATIONS.get(name) if isinstance(name,str) else None
    if (operation is None or name not in advertised(compatible_only=compatible_only)
            or type(value["version"]) is not int or value["version"] != operation.revision
            or not isinstance(val,dict) or val.keys() != operation.required):
        return _error("invalid",request_id)
    ref=val["reference"]
    if not isinstance(ref,str):
        return _error("invalid",request_id)
    if len(ref) > operation.max_payload or len(json.dumps(val,ensure_ascii=True,separators=(",",":"))) > operation.max_payload:
        return _error("oversized",request_id)
    if not _REF.fullmatch(ref):
        return _error("invalid",request_id)
    if (not isinstance(authority,Authority) or type(now) is not int
            or authority.workspace != workspace or not authority.principal or type(authority.expires) is not int
            or authority.expires <= now or not operation.rights <= authority.rights):
        return _error("denied",request_id)
    try:
        result=fetch(authority,ref)
    except OSError:
        return _error("temporary",request_id)
    if (not isinstance(result,dict) or result.keys() != operation.response or result["reference"] != ref
            or any(not isinstance(str_value,str) for str_value in result.values())):
        return _error("unavailable",request_id)
    if len(json.dumps(result,ensure_ascii=True,separators=(",",":")).encode("ascii")) > MAX_BODY:
        return _error("unavailable",request_id)
    return {"ok":True,"id":request_id,"result":result}


def _pairs(items):
    out = {}
    for k,v in items:
        if k in out:
            raise ValueError("Duplicate key.")
        out[k]=v
    return out


def _constant(_):
    raise ValueError("Non-finite JSON is not supported.")


def invoke_serialized(raw,authority,**dependencies):
    if not isinstance(raw,bytes):
        return _error("invalid")
    if len(raw)>MAX_BODY:
        return _error("oversized")
    try:
        parsed=json.loads(raw.decode("utf-8","strict"),object_pairs_hook=_pairs,parse_constant=_constant)
    except (ValueError,RecursionError):
        return _error("invalid")
    return invoke(parsed,authority,**dependencies)
