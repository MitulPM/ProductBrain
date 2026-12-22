"""Read-only owner-local review of a proposed product purpose/goal statement.

The case approval journal is not a product-wide authorization contract.
This operation supplies the reviewed exact source, not a receipt, a write
token, or an approved/observed statement. It cannot promote source wording.
"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3

if __package__:
    from .approval_owner import ApprovalOwner
    from .draft_store import _readonly
    from .evidence_api import _existing_product, _private_file
    from .evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from .local_approval_store import InvalidApproval, _exact, _require, _hex, _text, _utc
else:
    from approval_owner import ApprovalOwner
    from draft_store import _readonly
    from evidence_api import _existing_product, _private_file
    from evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from local_approval_store import InvalidApproval, _exact, _require, _hex, _text, _utc

_UNAVAILABLE = {"state":"unavailable"}
_MAX_QUOTE = 4096


def _candidate(root, product, locator, *, archived=False):
    _exact(locator, ("reference","source_id","start_line","end_line"))
    reference,source,start,end=(locator[k] for k in ("reference","source_id","start_line","end_line"))
    _hex(source)
    _require(type(start) is int and type(end) is int and 1<=start<=end<=20000,
             "Choose a precise line range.")
    with closing(_readonly(_private_file(root,"evidence-v1.sqlite3"))) as db:
        reader=EvidenceReader(db)
        exact=reader.passage(product,reference,start,end)
        _require(exact["source_id"]==source and 0<len(exact["raw"])<=_MAX_QUOTE,
                 "Choose the exact bounded source passage.")
        # Do not present superseded text as a present-purpose candidate. A
        # historical citation remains available via ordinary Evidence.
        corrected=(reader._has_table("explicit_evidence_revisions") and
                   db.execute("SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1",
                              (product,reference)).fetchone() is not None)
        _require(archived or not corrected,"Selected source has a linked correction.")
        wording=exact["raw"].decode("utf-8")
        _require(bool(wording.strip()),"Choose a nonempty statement.")
        checked={**locator,"caption":exact["caption"],"digest":sha256(exact["raw"]).hexdigest(),
                 "revision_digest":exact["content_sha"],"quote":wording}
        return (checked,corrected) if archived else checked


def read_statement_candidate(workspace, request, owner):
    root=Path(workspace)  # descriptor-backed path; never resolve to pathname
    try:
        _require(isinstance(owner,ApprovalOwner) and owner.root==root,
                 "The authenticated workspace owner is required.")
        _exact(request,("scope","request","product","category","locator","reason","effective_from"))
        product=request["product"]
        _hex(product)
        _require(request["category"] in ("purpose","goal"),"Choose purpose or goal.")
        _text(request["reason"],512)
        _utc(request["effective_from"])
        drafts=_private_file(root,"drafts-v1.sqlite3")
        _require(_existing_product(drafts)==product,"The active product changed.")
        candidate=_candidate(root,product,request["locator"])
        _require(_existing_product(drafts)==product and
                 _candidate(root,product,request["locator"])==candidate,
                 "The candidate source changed during review.")
        return {"state":"statement_candidate","request":request["request"],"product":product,
                "category":request["category"],"reason":request["reason"],
                "effective_from":request["effective_from"],"citation":candidate,
                "approval":"not_recorded","measured_outcome":"not_checked",
                "can_approve":False}
    except (InvalidApproval,OSError,sqlite3.Error,ValueError,TypeError,KeyError,
            DamagedRevision,InvalidLocator,MissingRevision):
        return _UNAVAILABLE
