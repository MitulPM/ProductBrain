"""Bounded current product understanding from independently verified decisions.

A saved draft is not a catalog, source coverage, or an approved outcome. This
projection uses the current owner's exact snapshot, approved receipts and
citation bytes. It deliberately does not infer purpose, goals or features.
"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

if __package__:
    from .draft_api import action as draft_action
    from .draft_store import _readonly
    from .evidence_api import _private_file, _existing_product
    from .evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from .local_product_diff import compare_local_product_diff
else:
    from draft_api import action as draft_action
    from draft_store import _readonly
    from evidence_api import _private_file, _existing_product
    from evidence_store import EvidenceReader, DamagedRevision, InvalidLocator, MissingRevision
    from local_product_diff import compare_local_product_diff

_UNAVAILABLE = {"state":"unavailable"}
_MAX_CASES=10
_MAX_ROW_BYTES=16_000
_MAX_RESPONSE_BYTES=150_000


def _pins(root, product, accepted):
    selected=accepted["selection"]["basis"]
    if selected["product"]!=product or not 1<=len(selected["pins"])<=16:
        raise ValueError("Invalid scoped receipt pins.")
    with closing(_readonly(_private_file(root,"evidence-v1.sqlite3"))) as db:
        reader=EvidenceReader(db)
        result=[]
        for pin in selected["pins"]:
            reference,first,last=(pin[k] for k in ("reference","start_line","end_line"))
            exact=reader.passage(product,reference,first,last)
            if exact["source_id"]!=pin["source_id"] or sha256(exact["raw"]).hexdigest()!=pin["digest"]:
                raise ValueError("Exact citation unavailable.")
            result.append({"reference":reference,"source_id":pin["source_id"],"digest":pin["digest"],
                           "start_line":first,"end_line":last,"caption":exact["caption"]})
        return result


def _fits(value, limit):
    return len(json.dumps(value,ensure_ascii=True,separators=(",",":")).encode("ascii"))<=limit


def read_product_cases(workspace, request, approval_owner, *, case_id=None):
    root=Path(workspace)  # preserve the owner's descriptor-backed directory
    try:
        path=_private_file(root,"drafts-v1.sqlite3")
        product=_existing_product(path)
        with closing(_readonly(path)) as db:
            draft=db.execute("SELECT draft FROM draft_workspace WHERE slot=1 AND product=?",(product,)).fetchone()[0]
            head=db.execute("SELECT revision FROM draft_heads WHERE product=? AND draft=?",(product,draft)).fetchone()
        base={"state":"case_understanding","product":product,"request":request,
              "purpose":"not_recorded_in_view","goals":"not_recorded_in_view",
              "features":"not_recorded_in_view","customer_catalog":"not_established",
              "measured_outcomes":"not_checked"}
        query={"mode":"latest_saved","product":product,"draft":draft}
        if head is None:
            if draft_action(root,"read_draft",query).get("state")=="draft":return _UNAVAILABLE
            return {**base,"rows":[],"total":0,"active_case":None,"partial":False}
        saved=draft_action(root,"read_draft",query)
        if saved.get("state")!="draft":
            return _UNAVAILABLE
        record=saved["record"]
        active=record["body"]["active_case"]
        cases=record["body"]["cases"]
        ordered=sorted(cases,key=lambda case:case["id"]!=active)
        if case_id is not None:
            ordered=[case for case in ordered if case["id"]==case_id]
            if len(ordered)!=1:return _UNAVAILABLE
        now=(approval_owner.clock() if approval_owner and approval_owner.clock is not None else datetime.now(timezone.utc))
        if not isinstance(now,datetime) or now.tzinfo is None:
            return _UNAVAILABLE
        utc=now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        def baseline(case_id):
            if approval_owner is None:return _UNAVAILABLE
            return approval_owner("read_baseline",{"product":product,"case_id":case_id,"recorded_at":utc,"effective_at":utc})
        def visible_history(case_id):
            return approval_owner("read_baseline_history",{"product":product,"case_id":case_id}).get("state")=="approval_history"
        checked=[]
        rows=[]
        partial=len(ordered)>_MAX_CASES
        for case in ordered[:_MAX_CASES]:
            accepted=baseline(case["id"])
            history=False
            row={"case_id":case["id"],"name":case["name"],"state":"unknown"}
            case_snapshot={"state":"saved_case","record":{**{k:record[k] for k in ("product","draft","revision","receipt")},"case":case}}
            projection=compare_local_product_diff(accepted,case_snapshot)
            if projection.get("state")=="draft_comparison":
                basis=accepted["selection"]["basis"]
                if basis["case_id"]!=case["id"] or basis["draft"]!=draft:
                    return _UNAVAILABLE
                metadata=projection["outcomes"][0]
                row.update(state="approved",approved_name=basis["draft_case"]["name"],receipt=accepted["receipt"],
                           version=accepted["version"],conditions=metadata["accepted"]["conditions"],
                           outcome=metadata["accepted"]["outcome"],proposal_state=metadata["status"],
                           protected=projection["protected"],excluded=projection["excluded"],
                           open_questions=projection["open_questions"],citations=_pins(root,product,accepted))
            elif accepted.get("state")=="needs_review":
                history=visible_history(case["id"])
                if history:row["state"]="needs_review"
            checked.append((case["id"],accepted,history))
            if not _fits(row,_MAX_ROW_BYTES):
                # Never cut source wording or material caveats to fit an overview.
                row={"case_id":case["id"],"name":case["name"],"state":"detail_unavailable"}
                partial=True
            if not _fits(rows+[row],_MAX_RESPONSE_BYTES):
                partial=True
                break
            rows.append(row)
        # Recheck every observed decision including omitted rows before any
        # summary is exposed. A linked correction or changed receipt cannot
        # arrive mid-read and leave obsolete wording in this projection.
        if any(baseline(case_id)!=accepted or
               (accepted.get("state")=="needs_review" and visible_history(case_id)!=history)
               for case_id,accepted,history in checked):
            return _UNAVAILABLE
        if draft_action(root,"read_draft",query)!=saved:
            return _UNAVAILABLE
        return {**base,"rows":rows,"total":len(cases),"active_case":active,"partial":partial}
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,IndexError,DamagedRevision,InvalidLocator,MissingRevision):
        return _UNAVAILABLE
