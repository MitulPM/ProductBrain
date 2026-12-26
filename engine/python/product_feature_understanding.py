"""Small read-only feature index for current owner Product understanding.

The existing FeatureOwner is the only source for membership and current
applicability. A catalog row is a recorded locator, not current knowledge.
No report outcome, feature promise, customer catalog, or causal claim is
inferred here. The exact feature receipt is the link to existing detail.
"""
from pathlib import Path
import sqlite3

if __package__:
    from .approval_owner import ApprovalOwner
    from .evidence_api import _existing_product, _private_file
    from .feature_owner import FeatureOwner, _stamp
    from .local_approval_store import _hex
else:
    from approval_owner import ApprovalOwner
    from evidence_api import _existing_product, _private_file
    from feature_owner import FeatureOwner, _stamp
    from local_approval_store import _hex

_UNAVAILABLE={"state":"unavailable"}
_MAX_FEATURES=5


def read_feature_summary(workspace,request,approval_owner):
    root=Path(workspace)
    try:
        if not isinstance(approval_owner,ApprovalOwner) or approval_owner.root!=root:
            return _UNAVAILABLE
        product=_existing_product(_private_file(root,"drafts-v1.sqlite3"))
        owner=FeatureOwner(approval_owner)
        now=_stamp(owner._now())
        def catalog():
            result=owner("list_features",{"product":product})
            if result.get("state")!="feature_catalog" or result.get("product")!=product:
                raise ValueError("No exact current catalog.")
            entries=result["features"]
            if not isinstance(entries,list) or len(entries)>20 or type(result["partial"]) is not bool:
                raise ValueError("Invalid bounded feature list.")
            return entries,result["partial"]
        entries,partial=catalog()
        rows=[];checked=[]
        seen=set()
        for entry in entries[:_MAX_FEATURES]:
            feature,receipt,title=(entry[k] for k in ("feature","receipt","title"))
            _hex(feature);_hex(receipt)
            if feature in seen or not isinstance(title,str) or not 0<len(title)<=160:
                return _UNAVAILABLE
            seen.add(feature)
            locator={"product":product,"feature":feature,"receipt":receipt,"recorded_at":now,"effective_at":now}
            current=owner("read_feature",locator)
            checked.append((locator,current))
            row={"feature":feature,"receipt":receipt,"recorded_title":title,
                 "state":"needs_review" if current.get("state")=="needs_review" else "unknown"}
            if current.get("state")=="feature":
                baseline=current["view"]["baseline"]
                if (current["feature"],current["receipt"],baseline["product"],baseline["feature"],baseline["revision"])!=(feature,receipt,product,feature,receipt) or current["view"]["title"]!=title:
                    return _UNAVAILABLE
                behaviors=[r for r in current["view"]["rows"] if r["kind"]=="behavior"]
                conflict=current["conflict"]
                if len(behaviors)!=2 or len({r["id"] for r in behaviors})!=2 or not current["case_locators"] or (len(current["report_locators"]),conflict["state"]) not in ((2,"open_question"),(0,"no_reports")) or conflict["policy_changed"] is not False:
                    return _UNAVAILABLE
                row.update(state="current",reviewed_cases=2,case_scopes=[r["cohort"] for r in behaviors],open_question="conflicting_reports" if conflict["state"]=="open_question" else "no_reports",
                           promise="unknown",measured_outcome="not_checked")
            rows.append(row)
        # All details use the identical recorded/effective cutoff, and every
        # admitted receipt and retained source is checked again before return.
        if catalog()!=(entries,partial) or any(owner("read_feature",locator)!=previous for locator,previous in checked):
            return _UNAVAILABLE
        if _existing_product(_private_file(root,"drafts-v1.sqlite3"))!=product:
            return _UNAVAILABLE
        return {"state":"feature_understanding","product":product,"request":request,"rows":rows,
                "partial":partial or len(entries)>_MAX_FEATURES}
    except (OSError,sqlite3.Error,ValueError,TypeError,LookupError):
        return _UNAVAILABLE
