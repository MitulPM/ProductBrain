"""Read-only exact owner route from an approved pin to its retained correction."""
from datetime import datetime, timezone
import sqlite3

if __package__:
    from .draft_api import action as draft
    from .local_product_diff import read_local_product_diff
    from .local_correction_deferral import action as deferral
else:
    from draft_api import action as draft
    from local_product_diff import read_local_product_diff
    from local_correction_deferral import action as deferral

_UNAVAILABLE={"state":"unavailable"}
_LIMIT=10


def action(owner, request):
    if type(request) is not dict or set(request)!={"product","draft","revision","receipt","case_id"}:
        return _UNAVAILABLE
    try:
        root=owner.root
        selector={"product":request["product"],"draft":request["draft"],"mode":"latest_saved"}
        snapshot=draft(root,"read_draft",selector)
        if snapshot.get("state")!="draft":return _UNAVAILABLE
        saved=snapshot["record"]
        if any(saved[k]!=request[k] for k in ("product","draft","revision","receipt")):
            return _UNAVAILABLE
        current=saved["body"]["active_case"]==request["case_id"]
        now=owner.clock() if owner.clock else datetime.now(timezone.utc)
        if not isinstance(now,datetime) or now.tzinfo is None:return _UNAVAILABLE
        utc=now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        def context(case_id):
            return owner.correction_context(request["product"],case_id,request["draft"],utc,include_review_time=True)
        def selected():
            check=read_local_product_diff(root,owner,request,correction_preview=True)
            if check.get("state")!="baseline_needs_review":return None
            item=check.get("source_correction")
            dated=context(request["case_id"])
            if not item or not dated or any(item[k]!=dated[k] for k in ("previous_receipt","original","replacement")):
                return None
            return dated
        prior=selected()
        if prior is None:return _UNAVAILABLE
        others=[row for row in saved["body"]["cases"] if row["id"]!=request["case_id"]]
        observed=[]
        proven=[]
        original,latest=prior["original"]["reference"],prior["replacement"]["reference"]
        for row in others[:_LIMIT]:
            found=context(row["id"])
            observed.append((row["id"],found))
            if found and found["original"]["reference"]==original and found["replacement"]["reference"]==latest:
                proven.append({"id":row["id"],"name":row["name"],"prior_receipt":found["previous_receipt"],
                               "approved_recorded_at":found["previous_review_recorded_at"],
                               "original_lines":{key:found["original"][key] for key in ("start_line","end_line")}})
        defer=deferral(owner,"read_current_correction_deferral") if current else None
        if defer and defer.get("correction")!="linked_source_correction":defer=None
        if (selected()!=prior or any(context(case_id)!=found for case_id,found in observed)
                or snapshot!=draft(root,"read_draft",selector)
                or (defer is not None and deferral(owner,"read_current_correction_deferral")!=defer)):
            return _UNAVAILABLE
        return {"state":"correction_route","scope":request,"previous_receipt":prior["previous_receipt"],
                "approved_recorded_at":prior["previous_review_recorded_at"],"original":prior["original"],
                "replacement":prior["replacement"],"source_revision_dates":"not_recorded",
                "materiality":"unknown","related":proven,"scope_partial":len(others)>_LIMIT,
                "current_draft_case":current,"deferral":defer}
    except (AttributeError,KeyError,TypeError,ValueError,LookupError,OSError,sqlite3.Error):
        return _UNAVAILABLE
