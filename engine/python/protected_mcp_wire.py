"""Pure private wire contract for a future independently admitted MCP helper.

No file, process, socket, renderer or grant operation. Root/controller must
authenticate exact immutable binding bytes; parsing is not recipient proof.
"""
from dataclasses import dataclass
import base64
import binascii
import hashlib
import json
import re

ID=re.compile(r"[a-f0-9]{32}\Z")
REF=re.compile(r"[a-f0-9]{32}#text\Z")
SHA=re.compile(r"[a-f0-9]{64}\Z")
MAX_REPLY=16384
MAX_QUOTE=8192
FIELDS=("bytes","reference")


def require(ok):
    if not ok:raise ValueError("Exact protected MCP wire unavailable.")


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


@dataclass(frozen=True)
class Binding:
    product:str
    session_id:str

    def __post_init__(self):
        require(type(self.product) is type(self.session_id) is str and ID.fullmatch(self.product) and ID.fullmatch(self.session_id))


def binding_bytes(binding):
    require(type(binding) is Binding)
    return canonical({"product":binding.product,"session_id":binding.session_id})


def parse_binding(raw,expected_sha,admitted_session_id):
    """Expected digest/session supplied by reviewed root admission, never tool args."""
    require(type(raw) is bytes and 0<len(raw)<=256 and type(expected_sha) is str
            and SHA.fullmatch(expected_sha) and hashlib.sha256(raw).hexdigest()==expected_sha
            and type(admitted_session_id) is str and ID.fullmatch(admitted_session_id))
    def unique(pairs):
        row={}
        for key,value in pairs:
            require(key not in row);row[key]=value
        return row
    try:
        row=json.loads(raw,object_pairs_hook=unique)
        require(type(row) is dict and set(row)=={"product","session_id"} and canonical(row)==raw)
        result=Binding(row["product"],row["session_id"])
        require(result.session_id==admitted_session_id)
        return result
    except (UnicodeError,TypeError,ValueError,RecursionError):raise ValueError("Exact protected MCP binding unavailable.") from None


def request(binding,reference):
    """Only reference comes from the tool. Product stays immutable."""
    require(type(binding) is Binding and type(reference) is str and REF.fullmatch(reference))
    return canonical({"operation":"read_evidence","product":binding.product,"reference":reference,"fields":list(FIELDS)})


def encode_passage(projection,reference,digest):
    """Exact canonical nested reply; no extra metadata and no truncation."""
    require(type(reference) is str and REF.fullmatch(reference) and type(digest) is str and SHA.fullmatch(digest)
            and type(projection) is dict and set(projection)==set(FIELDS)
            and projection["reference"]==reference and type(projection["bytes"]) is str
            and len(projection["bytes"])<=MAX_REPLY)
    try:
        raw=base64.b64decode(projection["bytes"],validate=True)
        require(0<len(raw)<=MAX_QUOTE and base64.b64encode(raw).decode("ascii")==projection["bytes"]
                and hashlib.sha256(raw).hexdigest()==digest)
        raw.decode("utf-8","strict")
    except (ValueError,UnicodeError,binascii.Error):raise ValueError("Exact protected MCP passage unavailable.") from None
    result=canonical({"state":"passage","passage":projection})
    require(len(result)<=MAX_REPLY)
    return result
