"""One ordinary owner-scoped review prompt, not a background scan."""
if __package__:
    from .attention_fixture import read_unchecked
    from .overview_api import action as overview
    from .local_measurement_watch import current_open_watch
else:
    from attention_fixture import read_unchecked
    from overview_api import action as overview
    from local_measurement_watch import current_open_watch


def read_local_attention(workspace, approval_owner):
    result = read_unchecked()
    scoped = overview(workspace, {"scope":"current","request":"0"*32}, approval_owner=approval_owner,
                      include_attention_reason=True)
    if scoped.get("state") == "overview" and (scoped.get("decision") or {}).get("state") == "needs_review":
        # Do not infer materiality, disclose other cases, mark work quiet, or
        # create a new urgency/event record on each read.
        result["current_decision"] = "review_needed"
        if scoped["decision"].get("reason") == "linked_source_correction":
            result["current_reason"] = "linked_source_correction"
    watch=current_open_watch(approval_owner)
    if watch is not None:result["current_measurement_watch"]=watch
    return result
