"""An inspectable local packet, never a send, grant, or executable check."""
from dataclasses import fields
from hashlib import sha256
import json

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_build_target import ReviewedChecks, active_identity
    from .check_review_owner import CheckReviewOwner
    from .local_approval_store import _exact, _hex, _metadata, _require
else:
    from approval_owner import ApprovalOwner
    from approved_build_target import ReviewedChecks, active_identity
    from check_review_owner import CheckReviewOwner
    from local_approval_store import _exact, _hex, _metadata, _require

_LIMIT=12*1024
_LOCATOR=("reference","start_line","end_line")


def preview_implementation_packet(approval_owner, request):
    """Call only from an already authenticated, serialized workspace owner."""
    unavailable={"state":"unavailable"}
    if not isinstance(approval_owner,ApprovalOwner):
        return unavailable
    try:
        _exact(request,{"product","case_id","baseline_receipt","baseline_version","citation","check_receipt"})
        product,case,receipt=(_hex(request[key]) for key in ("product","case_id","baseline_receipt"))
        version=request["baseline_version"]
        _require(type(version) is int and version>0,"Select an exact decision version.")
        citation=request["citation"]
        _exact(citation,set(_LOCATOR))
        start,end=(citation[key] for key in _LOCATOR[1:])
        whole_source=start is None and end is None
        line_range=type(start) is int and type(end) is int and 1<=start<=end
        # Live approval resolution verifies source bounds. The requested
        # locator must then match the complete reviewed pin below.
        _require(type(citation["reference"]) is str and (whole_source or line_range),
                 "Select an exact citation.")
        selected_check=request["check_receipt"]
        if selected_check is not None:
            _hex(selected_check)
        checks=CheckReviewOwner(approval_owner)
        accepted=checks._resolve(product,case)
        identity=active_identity(accepted)
        _require(identity[:5]==(approval_owner.workspace_binding,product,case,receipt,version),
                 "Select the active source-backed decision.")
        selection=accepted["selection"]
        pins=[{key:pin[key] for key in _LOCATOR} for pin in selection["basis"]["pins"]]
        _require(pins.count(citation)==1,"Select a reviewed source locator.")
        check_input={"product":product,"case_id":case,"baseline_receipt":receipt}
        reviewed=checks("read_current_build_checks",check_input) if selected_check is None else checks(
            "read_build_checks",{**check_input,"check_receipt":selected_check})
        projection={"state":"missing_or_ambiguous"}
        if reviewed.get("state")=="reviewed_checks":
            typed=ReviewedChecks(**{field.name:reviewed[field.name] for field in fields(ReviewedChecks)})
            _require((typed.baseline_receipt,typed.baseline_version,typed.selection_digest)==identity[3:]
                     and selected_check in (None,typed.check_receipt),"Select the matching typed review.")
            projection={"state":"reviewed","receipt":typed.check_receipt,
                        "expected_comment":typed.expected_comment,"expected_seats":typed.expected_seats}
        elif selected_check is not None:
            return unavailable
        _require(active_identity(checks._resolve(product,case))==identity,"Review changed while preparing the packet.")
        meta=selection["metadata"]
        _metadata(meta)
        packet={"schema":"productbrain-local-implementation-v1","case":case,
                "decision":{"receipt":receipt,"version":version},
                "conditions":meta["conditions"],"outcome":meta["outcome"],"protections":meta["protections"],
                "exclusions":meta["exclusions"],"questions":meta["questions"],
                "citation":{key:citation[key] for key in _LOCATOR},"checks":projection,"transfer_allowed":False}
        wire=json.dumps(packet,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
        if len(wire)>_LIMIT:
            return unavailable
        return {"state":"implementation_packet","packet":json.loads(wire),"packet_digest":sha256(wire).hexdigest()}
    except (KeyError,TypeError,ValueError,OverflowError):
        return unavailable
