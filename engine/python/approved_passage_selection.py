"""Owner-private exact approved citation projection, NOT a grant issuer.

This closes the data-scope prerequisite independently of host qualification.
Only the authenticated desktop owner review may project this selection without
recipient authority. No ordinary CLI/MCP operation calls it. Existing whole-file
GrantStore adapter contracts are unchanged. A returned selection or candidate projection
is never permission to deliver: a future trusted recipient grant must bind it
to exact process/incarnation/purpose, serialize revoke and final transport write.
"""
from base64 import b64encode
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import re
import sqlite3

if __package__:
    from .approval_owner import ApprovalOwner
    from .draft_store import _readonly
    from .evidence_api import _private_file
    from .evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
else:
    from approval_owner import ApprovalOwner
    from draft_store import _readonly
    from evidence_api import _private_file
    from evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision

_ID=re.compile(r"[0-9a-f]{32}\Z")
_REF=re.compile(r"[0-9a-f]{32}#text\Z")
_DIGEST=re.compile(r"[0-9a-f]{64}\Z")
MAX_PASSAGE_BYTES=12*1024
FIELDS=("reference","bytes")


@dataclass(frozen=True)
class PassageSelection:
    workspace_binding:str
    owner_session:str
    product:str
    case_id:str
    receipt:str
    version:int
    source_id:str
    reference:str
    start_line:int
    end_line:int
    digest:str
    fields:tuple=FIELDS


def _valid(value,pattern):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def _current_pin(owner, product, case_id, receipt, version, reference, start, end):
    if (not isinstance(owner,ApprovalOwner) or not all(_valid(value,_ID) for value in (product,case_id,receipt))
            or type(version) is not int or not 1<=version<2**53 or not _valid(reference,_REF)
            # No implicit whole-file grant, even when a broad existing pin
            # is present. This first bounded contract requires explicit lines.
            or type(start) is not int or type(end) is not int or not 1<=start<=end<=20000):
        return None
    now=(owner.clock or (lambda:datetime.now(timezone.utc)))()
    if not isinstance(now,datetime) or now.tzinfo is None:
        return None
    utc=now.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
    live=owner("read_baseline",{"product":product,"case_id":case_id,"recorded_at":utc,"effective_at":utc})
    if live.get("state")!="accepted" or (live.get("receipt"),live.get("version"))!=(receipt,version):
        return None
    basis=live["selection"]["basis"]
    if (basis["product"],basis["case_id"],basis["incarnation"])!=(product,case_id,owner.workspace_binding):
        return None
    pins=[pin for pin in basis["pins"] if (pin["reference"],pin["start_line"],pin["end_line"])==(reference,start,end)]
    if len(pins)!=1:
        return None
    pin=pins[0]
    if (pin["source_head"]!=reference or not _valid(pin["source_id"],_ID) or not _valid(pin["digest"],_DIGEST)):
        return None
    return PassageSelection(owner.workspace_binding,owner.session,product,case_id,receipt,version,
                            pin["source_id"],reference,start,end,pin["digest"])


def select_current_passage(owner, product, case_id, receipt, version, reference, start_line, end_line):
    """Read-only selection candidate from an explicit current exact pin.

    No arbitrary narrower/wider locator, historical receipt, or second case.
    Selection is private typed state, not a grant, preview consent or token.
    """
    try:
        return _current_pin(owner,product,case_id,receipt,version,reference,start_line,end_line)
    except (OSError,sqlite3.Error,KeyError,TypeError,ValueError,LookupError,AttributeError):
        return None


def _read_exact(owner, selection):
    path=_private_file(owner.root,"evidence-v1.sqlite3")
    with closing(_readonly(path)) as db:
        store=EvidenceReader(db)
        passage=store.passage(selection.product,selection.reference,selection.start_line,selection.end_line)
        raw=passage["raw"]
        if (passage["reference"]!=selection.reference or passage["source_id"]!=selection.source_id
                or not isinstance(raw,bytes) or not 0<len(raw)<=MAX_PASSAGE_BYTES
                or sha256(raw).hexdigest()!=selection.digest):
            return None
        return {"reference":selection.reference,"bytes":b64encode(raw).decode("ascii")}


def read_candidate(owner, selection):
    """Compute exact approved projection for *future* owner broker review.

    Return generic None on denial. No token, recipient, scope metadata, title,
    line count, digest, unrelated text, or parent bytes. Twice check current
    approval and exact stored session; final transport fence remains separate.
    """
    try:
        if (not isinstance(owner,ApprovalOwner) or not isinstance(selection,PassageSelection)
                or selection.fields!=FIELDS
                or (selection.workspace_binding,selection.owner_session)!=(owner.workspace_binding,owner.session)):
            return None
        args=(selection.product,selection.case_id,selection.receipt,selection.version,
              selection.reference,selection.start_line,selection.end_line)
        if select_current_passage(owner,*args)!=selection:
            return None
        candidate=_read_exact(owner,selection)
        if candidate is None or select_current_passage(owner,*args)!=selection:
            return None
        return candidate
    except (DamagedRevision,InvalidLocator,MissingRevision,OSError,sqlite3.Error,KeyError,TypeError,ValueError,LookupError):
        return None
