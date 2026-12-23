"""Compare one authenticated accepted case with one scoped saved proposal.

This pure projection does not resolve receipts, establish applicability,
infer protected outcomes, or change the accepted baseline.
"""
from datetime import datetime, timezone
import json

if __package__:
    from .draft_api import action as draft_action
    from .local_approval_store import _hex, _metadata, InvalidApproval
else:
    from draft_api import action as draft_action
    from local_approval_store import _hex, _metadata, InvalidApproval


def compare_local_product_diff(accepted, proposal):
    unavailable={"state":"unavailable"}
    try:
        if accepted["state"]!="accepted" or proposal["state"]!="saved_case":
            return unavailable
        selection=accepted["selection"]
        basis, metadata=selection["basis"],selection["metadata"]
        current=proposal["record"]
        case=current["case"]
        _metadata(metadata)
        receipt=_hex(accepted["receipt"])
        draft_receipt=_hex(current["receipt"])
        identity=tuple(_hex(basis[k]) for k in ("product","draft","case_id"))
        if identity!=(_hex(current["product"]),_hex(current["draft"]),_hex(case["id"])):
            return unavailable
        revision,baseline_revision,version=current["revision"],basis["draft_revision"],accepted["version"]
        if any(type(v) is not int or not 1<=v<2**53 for v in (revision,baseline_revision,version)):
            return unavailable
        if revision<baseline_revision or (revision==baseline_revision and (draft_receipt!=basis["draft_receipt"] or
                {k:case[k] for k in ("name","condition","outcome")}!=basis["draft_case"])):
            return unavailable
        condition,outcome=case["condition"],case["outcome"]
        if not isinstance(condition,str) or len(condition)>4096 or (
                outcome is not None and (not isinstance(outcome,str) or len(outcome)>4096)):
            return unavailable
    except (KeyError,TypeError,ValueError,InvalidApproval):
        return unavailable

    same_condition=bool(condition.strip()) and metadata["conditions"]==[{"condition":condition}]
    comparable=same_condition and outcome is not None and bool(outcome.strip())
    if not same_condition:
        status,reason="unknown","conditions_not_exactly_comparable"
    elif not comparable:
        status,reason="unknown","proposal_outcome_not_recorded"
    else:
        status,reason=("outcome_unchanged" if outcome==metadata["outcome"] else "outcome_changed"),None
    def disclosure(key, status):
        item=metadata[key]
        return {"coverage":item["state"],"rows":[{"text":value,"status":status} for value in item["items"]]}

    projection = {"state":"draft_comparison","coverage":"partial","product":identity[0],"case_id":identity[2],
            "accepted":{"receipt":receipt,"version":version},"draft":{"revision":revision},
            "outcomes":[{"status":status,"reason":reason,
                         "accepted":{"conditions":[dict(row) for row in metadata["conditions"]],
                                     "outcome":metadata["outcome"]},
                         "proposed":{"condition":condition,"outcome":outcome}}],
            "protected":disclosure("protections","fulfillment_unresolved"),
            "excluded":disclosure("exclusions","not_evaluated"),
            "open_questions":disclosure("questions","open"),
            "gaps":[{"kind":"dependencies","status":"unknown"},
                    {"kind":"proposal_evidence","status":"not_verified"},
                    {"kind":"other_customer_outcomes","status":"unknown"}]}

    # Raw fallback uses only exact saved draft values; an approved wording
    # can differ from the earlier draft. Missing or malformed raw sections
    # are withheld without pretending we can reconstruct them from approval.
    fields=("name","condition","outcome")
    earlier=basis.get("draft_case")
    proposed={key:case.get(key) for key in fields}
    def exact_case(value):
        return type(value) is dict and set(value)==set(fields) and all(
            (key=="outcome" and value[key] is None) or type(value[key]) is str and len(value[key])<=4096
            for key in fields)
    if exact_case(earlier) and exact_case(proposed):
        try:
            previous_receipt=_hex(basis["draft_receipt"])
            projection["raw_revisions"]={
                "earlier":{"revision":baseline_revision,"receipt":previous_receipt,"case":dict(earlier)},
                "selected":{"revision":revision,"receipt":draft_receipt,"case":proposed}}
        except (KeyError,InvalidApproval,ValueError,TypeError):
            pass
    return projection


def read_local_product_diff(workspace, approval_owner, request, *, correction_preview=False, include_citation_count=False):
    """Authenticate in the ordinary owner dispatcher before invoking."""
    unavailable={"state":"unavailable"}
    if type(request) is not dict or set(request)!={"product","draft","case_id","revision","receipt"}:
        return unavailable
    current=draft_action(workspace,"read_draft",request)
    if current.get("state")!="saved_case":
        return unavailable
    now=approval_owner.clock() if approval_owner.clock is not None else datetime.now(timezone.utc)
    if not isinstance(now,datetime) or now.tzinfo is None:
        return unavailable
    utc=now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
    baseline_request={
        "product":request["product"],"case_id":request["case_id"],"recorded_at":utc,"effective_at":utc,
    }
    accepted=approval_owner("read_baseline",baseline_request)
    if draft_action(workspace,"read_draft",request)!=current:
        return unavailable
    # The saved case and cited approval are backed by separate stores.
    # A source correction can arrive during the saved case re-read.
    refreshed=approval_owner("read_baseline",baseline_request)
    if draft_action(workspace,"read_draft",request)!=current:
        return unavailable
    if refreshed == {"state":"needs_review"}:
        result = {"state":"baseline_needs_review","product":request["product"],"case_id":request["case_id"],
                  "draft_revision":request["revision"]}
        if not correction_preview:
            return result
        identity = (request["product"],request["case_id"],request["draft"],utc)
        correction = approval_owner.correction_context(*identity)
        if (correction is not None and approval_owner("read_baseline",baseline_request)==refreshed
                and draft_action(workspace,"read_draft",request)==current
                and approval_owner.correction_context(*identity)==correction):
            result["source_correction"] = {**correction,"draft":request["draft"],"draft_receipt":request["receipt"]}
        return result
    if refreshed!=accepted:
        return unavailable
    result = compare_local_product_diff(refreshed,current)
    if include_citation_count and result.get("state") == "draft_comparison":
        # Accepted resolution has reopened every exact pin. Count distinct
        # locators, not files, references in prose or attached source rows.
        pins = refreshed["selection"]["basis"]["pins"]
        result["verified_cited_passages"] = len({
            (pin["reference"],pin["start_line"],pin["end_line"]) for pin in pins
        })
    return result


def read_other_saved_cases(workspace, approval_owner, request):
    """Read a bounded group of exact saved cases; no inferred applicability."""
    unavailable = {"state": "unavailable"}
    fields={"product","draft","case_id","revision","receipt","baseline_receipt"}
    if type(request) is not dict or set(request) not in (fields,fields|{"view"}):
        return unavailable
    matrix="view" in request
    if matrix and request["view"]!="fixed_matrix":
        return unavailable
    expected = request["baseline_receipt"]
    request = {k:v for k,v in request.items() if k not in {"baseline_receipt","view"}}
    selected = draft_action(workspace, "read_draft", request)
    if selected.get("state") != "saved_case":
        return unavailable
    scope = {"product":request["product"],"draft":request["draft"],"mode":"latest_saved"}
    snapshot = draft_action(workspace, "read_draft", scope)
    if snapshot.get("state") != "draft":
        return unavailable
    record = snapshot["record"]
    if any(record[key] != request[key] for key in ("product","draft","revision","receipt")):
        return unavailable
    now = approval_owner.clock() if approval_owner.clock is not None else datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None:
        return unavailable
    utc = now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
    def baseline(case_id):
        return approval_owner("read_baseline", {"product":request["product"],"case_id":case_id,
                                                  "recorded_at":utc,"effective_at":utc})
    anchor = baseline(request["case_id"])
    if anchor.get("receipt")!=expected or compare_local_product_diff(anchor, selected).get("state") != "draft_comparison":
        return unavailable
    others = [case for case in record["body"]["cases"] if case["id"] != request["case_id"]]
    observed = []
    rows = []
    cases=([selected["record"]["case"]]+others[:10]) if matrix else others[:10]
    for case in cases:
        case_id=case["id"]
        accepted = anchor if case_id==request["case_id"] else baseline(case_id)
        observed.append((case_id, accepted))
        row={"case_id":case_id,"name":case["name"],"state":"unknown"}
        if matrix:
            # A saved proposal is not an approved outcome or effect. Unknown
            # existing behavior is kept unknown, never filled from this draft.
            row["proposal"]={"condition":case["condition"],"outcome":case["outcome"]}
        projection=compare_local_product_diff(accepted,{"state":"saved_case","record":{
            **{key:record[key] for key in ("product","draft","revision","receipt")},
            "case":case}})
        if projection.get("state")=="draft_comparison":
            row.update(state="compared",outcome=projection["outcomes"][0],protected=projection["protected"])
            if matrix:
                basis=accepted["selection"]["basis"]
                row.update(approval=projection["accepted"],excluded=projection["excluded"],
                           open_questions=projection["open_questions"],
                           pins=[{key:pin[key] for key in ("source_id","reference","start_line","end_line","digest")}
                                 for pin in basis["pins"]])
        elif accepted.get("state")=="needs_review":
            row["state"]="needs_review"
        rows.append(row)
    if any(baseline(case_id)!=accepted for case_id,accepted in observed) or baseline(request["case_id"])!=anchor or draft_action(workspace,"read_draft",scope)!=snapshot:
        return unavailable
    result={"state":"other_saved_cases","product":request["product"],"draft":request["draft"],
            "case_id":request["case_id"],"revision":request["revision"],"receipt":request["receipt"],
            "rows":rows,"total":len(others)}
    if matrix:
        result.update(state="fixed_case_matrix",baseline_receipt=expected,total=len(others)+1)
        # Do not truncate an exact approved qualifier, pin or row to fit IPC.
        if len(json.dumps(result,ensure_ascii=False,separators=(",",":")).encode("utf-8"))>128*1024:
            return unavailable
    return result
