"""Private typed expectations from one real owner-reviewed build-check receipt.

Unlike portable_handoff, this ordinary schema does not claim that approved
owner wording or typed targets are verbatim source evidence. A citation is
reviewed context. Only the independently approved boolean and seat-count checks
are typed; all untyped approved conditions, outcomes and boundaries stay blocked.
No build observation, execution, recipient grant, or external transfer.
"""
from hashlib import sha256
import csv
import json

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_build_target import active_identity
    from .check_review_owner import CheckReviewOwner
    from .developer_contracts import _csv_columns, _markdown, _wire
    from .local_approval_store import _exact, _hex, _metadata, _require
    from .local_implementation_packet import preview_implementation_packet
    from .local_product_diff import read_local_product_diff
else:
    from approval_owner import ApprovalOwner
    from approved_build_target import active_identity
    from check_review_owner import CheckReviewOwner
    from developer_contracts import _csv_columns, _markdown, _wire
    from local_approval_store import _exact, _hex, _metadata, _require
    from local_implementation_packet import preview_implementation_packet
    from local_product_diff import read_local_product_diff

FORMATS={"engineering-markdown":"engineering","coding-agent-json":"coding-agent","qa-csv":"qa"}
FIELDS={"kind","product","case_id","draft","revision","receipt","baseline_receipt","baseline_version",
        "citation","check_receipt","format","audience"}
SCHEMA="productbrain-reviewed-check-contract-v1"
LIMIT=64*1024
_LOCATOR={"reference","start_line","end_line"}
_META=["schema","scope","decision","typedReview","source","accepted","scopeDigest","checksDigest",
       "audience","format","templateRevision","transferAllowed","executionAllowed","digest"]
_CHECK=["id","kind","wording","status","expected","forbidden","blockedReason","protected"]


class ReviewedSerializerUnavailable(ValueError):
    """Only a selected serializer failed after the exact authority was rechecked."""
    def __init__(self,fmt,reason):
        super().__init__("Reviewed serializer unavailable")
        self.format=fmt
        self.reason=reason


def _digest(value):
    return sha256(_wire(value)).hexdigest()


def reviewed_contract(owner,request,*,with_preview=False):
    _require(isinstance(owner,ApprovalOwner),"An authenticated local owner is required.")
    _exact(request,FIELDS)
    fmt=request["format"]
    _require(request["kind"]=="reviewed_check_contract" and type(fmt) is str and fmt in FORMATS
             and request["audience"]==FORMATS[fmt],"The selected private serializer is not available.")
    product,case,draft,receipt,baseline,check=(_hex(request[key]) for key in
        ("product","case_id","draft","receipt","baseline_receipt","check_receipt"))
    revision,version=request["revision"],request["baseline_version"]
    _require(type(revision) is int and type(version) is int and revision>0 and version>0,"Select exact current revisions.")
    citation=request["citation"]
    _exact(citation,_LOCATOR)
    scope={"product":product,"case_id":case,"draft":draft,"revision":revision,"receipt":receipt}
    packet_request={"product":product,"case_id":case,"baseline_receipt":baseline,"baseline_version":version,
                    "citation":citation,"check_receipt":check}
    projection=read_local_product_diff(owner.root,owner,scope)
    _require(projection.get("state")=="draft_comparison" and projection["accepted"]=={"receipt":baseline,"version":version},
             "The selected draft and approved basis are no longer current.")
    resolved=CheckReviewOwner(owner)
    accepted=resolved._resolve(product,case);identity=active_identity(accepted)
    _require(identity[:5]==(owner.workspace_binding,product,case,baseline,version),"The approved decision changed.")
    selection=accepted["selection"];basis=selection["basis"];meta=selection["metadata"]
    _metadata(meta)
    pins=basis["pins"]
    _require(len(pins)==1 and {key:pins[0][key] for key in _LOCATOR}==citation,
             "Select the exact single reviewed pin.")
    packet=preview_implementation_packet(owner,packet_request)
    _require(packet.get("state")=="implementation_packet","An exact reviewed typed check receipt is required.")
    typed=packet["packet"]["checks"]
    _require(typed.get("state")=="reviewed" and typed["receipt"]==check and type(typed["expected_comment"]) is bool
             and type(typed["expected_seats"]) is int and 0<=typed["expected_seats"]<=999999,
             "Exact independently reviewed typed checks are required.")
    pin={key:pins[0][key] for key in ("source_id","reference","start_line","end_line","digest")}
    source={**pin,"attribution":"Reviewed context, not verbatim proof of each typed assertion or customer effect."}
    scoped={**scope,"approved_draft_revision":basis["draft_revision"],"approved_draft_receipt":basis["draft_receipt"]}
    decision={"receipt":baseline,"version":version,"selectionDigest":identity[5]}
    typed_review={"receipt":check,"expectedComment":typed["expected_comment"],"expectedSeats":typed["expected_seats"]}
    rows=[]
    def ready(identifier,kind,wording,expected,forbidden,protected=False):
        rows.append({"id":identifier,"kind":kind,"wording":wording,"status":"ready","expected":expected,
                     "forbidden":forbidden,"blockedReason":None,"protected":protected})
    ready("comment","interaction","Owner-reviewed comment persistence",
          {"unit":"boolean","operator":"eq","value":typed_review["expectedComment"]},
          {"unit":"boolean","operator":"ne","value":typed_review["expectedComment"]})
    ready("paid-seats","billing","Owner-reviewed paid-seat count",
          {"unit":"seats","operator":"eq","value":typed_review["expectedSeats"]},
          {"unit":"seats","operator":"ne","value":typed_review["expectedSeats"]},True)
    def blocked(identifier,kind,wording,reason,protected=False):
        rows.append({"id":identifier,"kind":kind,"wording":wording,"status":"blocked","expected":None,
                     "forbidden":None,"blockedReason":reason,"protected":protected})
    blocked("approved-outcome","case",meta["outcome"],
            "This recorded intent is not an independently typed assertion. Only the two selected checks are typed.")
    for key,kind,label in (("protections","qualifier","Recorded protection"),("exclusions","exclusion","Explicit exclusion"),
                           ("questions","open-question","Unresolved question")):
        boundary=meta[key]
        if boundary["state"]=="recorded":
            for idx,wording in enumerate(boundary["items"],1):
                blocked(f"{key}-{idx}",kind,wording,
                        f"{label} has no independently reviewed corresponding typed assertion in this contract.",key=="protections")
        elif boundary["state"]=="unknown":
            blocked(key+"-unknown",kind,label+" coverage is unknown.",
                    "Do not create an expected result from unknown information.")
    scope_payload={"scope":scoped,"decision":decision,"typedReview":typed_review,"source":source,"accepted":meta}
    body={"schema":SCHEMA,**scope_payload,"scopeDigest":_digest(scope_payload),"checksDigest":_digest(rows),
          "checks":rows,"audience":FORMATS[fmt],"format":fmt,"templateRevision":"local-reviewed-checks-v1",
          "transferAllowed":False,"executionAllowed":False}
    artifact={**body,"digest":_digest(body)}
    renderer={"engineering-markdown":_markdown,"coding-agent-json":_wire,
              "qa-csv":lambda value:_csv_columns(value,_META,_CHECK)}[fmt]
    failure=None
    try:
        data=renderer(artifact)
        if len(data)>LIMIT:failure="file_budget"
    except (ValueError,TypeError,OverflowError,csv.Error):
        failure="serializer_error"
    # Re-read the full exact case and the selected typed review before a
    # preview can be admitted, and again when the private save re-renders.
    _require(read_local_product_diff(owner.root,owner,scope)==projection
             and active_identity(resolved._resolve(product,case))==identity
             and preview_implementation_packet(owner,packet_request)==packet,"The exact reviewed check scope changed.")
    if failure:raise ReviewedSerializerUnavailable(fmt,failure)
    display={"title":"Reviewed build-check expectations","scope":scoped,"decision":decision,
             "source":source,"typedReview":typed_review,"accepted":meta,"checks":rows,"checksDigest":body["checksDigest"]}
    # The reviewed-contract renderer uses the exact selected document and
    # structured display. Non-Markdown formats do not depend on Markdown.
    # Keep the existing preview_text string field; Markdown remains exact.
    preview=data if fmt=="engineering-markdown" else b"Review the selected private file and its exact checked details."
    return (data,preview,display) if with_preview else data
