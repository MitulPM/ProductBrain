"""Bounded read-only Product overview for the authenticated desktop."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file
    from .draft_api import action as draft_action
    from .local_product_diff import read_local_product_diff
    from .product_projection import ScopedRecord, View, project
    from .product_case_understanding import read_product_cases
    from .product_statement_preflight import read_statement_candidate
    from .product_feature_understanding import read_feature_summary
    from .local_case_browse import browse as case_browse, detail as case_detail
else:
    from draft_store import DraftStore
    from evidence_api import _private_file
    from draft_api import action as draft_action
    from local_product_diff import read_local_product_diff
    from product_projection import ScopedRecord, View, project
    from product_case_understanding import read_product_cases
    from product_statement_preflight import read_statement_candidate
    from product_feature_understanding import read_feature_summary
    from local_case_browse import browse as case_browse, detail as case_detail

_REQUEST = re.compile(r"[0-9a-f]{16,64}\Z")


def _fixture():
    return (
        ScopedRecord("fixture-a", "a-obs", "1", "observation", "Request to add free guests",
                     observations=(View("note-a#text", "One customer asked for free guest access."),)),
        ScopedRecord("fixture-b", "b-feature", "1", "feature", "Duplicate-file detection",
                     approved_intent=(View("receipt-b", "Keep same-named files from different origins."),),
                     implementation=(View("build-b", "Compare exact origin before deduplication."),),
                     checks=(View("check-b", "Same-named files from two plans stayed separate."),)),
    )


def action(workspace, value, *, is_fixture=False, approval_owner=None, include_attention_reason=False):
    if (not isinstance(value, dict) or not isinstance(value.get("request"), str)
            or not _REQUEST.fullmatch(value["request"])):
        return {"state":"unavailable"}
    scope = value.get("scope")
    if scope=="current-case-browse":
        return case_browse(approval_owner,value)
    if scope=="current-case-browse-detail":
        return case_detail(approval_owner,value)
    if scope=="product-statement-candidate":
        return read_statement_candidate(workspace,value,approval_owner)
    if scope in ("pending-investigations","pending-investigation"):
        if __package__:
            from .approval_owner import ApprovalOwner
            from .investigation import pending
        else:
            from approval_owner import ApprovalOwner
            from investigation import pending
        if is_fixture or not isinstance(approval_owner,ApprovalOwner) or approval_owner.root!=Path(workspace):
            return {"state":"unavailable"}
        return pending(workspace,value)
    if value.keys() != {"scope","request"}:
        return {"state":"unavailable"}
    if scope=="recovery-configuration":
        if __package__:
            from .approval_owner import ApprovalOwner
            from .workspace_recovery import recovery_configuration
        else:
            from approval_owner import ApprovalOwner
            from workspace_recovery import recovery_configuration
        if is_fixture or not isinstance(approval_owner,ApprovalOwner) or approval_owner.root!=Path(workspace):
            return {"state":"unavailable"}
        return {**recovery_configuration(),"request":value["request"]}
    if scope=="current-case-understanding":
        return read_product_cases(workspace,value["request"],approval_owner)
    if scope=="current-feature-understanding":
        return read_feature_summary(workspace,value["request"],approval_owner)
    if is_fixture and scope in ("fixture-a", "fixture-b"):
        return {"state":"overview", "scope":scope, "focus":None, **project(_fixture(), scope, value["request"])}
    include_citations = scope == "current-citation-coverage"
    if scope != "current" and not include_citations:
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), "drafts-v1.sqlite3")
        if not path.exists():
            return {"state":"unavailable"}
        with closing(DraftStore(path)) as store:
            active = store.initial()
        # The draft selects the case. Its wording is not product knowledge.
        draft = (active["body"]["title"] or None) if active["revision"] else None
        decision = None
        citations = {"state":"not_checked"}
        if active["revision"] and approval_owner is not None:
            binding = {key:active[key] for key in ("product","draft","revision","receipt")}
            case_id = active["body"]["active_case"]
            comparison = read_local_product_diff(workspace, approval_owner,
                                                 {**binding,"case_id":case_id},include_citation_count=include_citations,
                                                 correction_preview=include_attention_reason)
            if comparison["state"] == "draft_comparison":
                accepted = comparison["outcomes"][0]["accepted"]
                decision = {"state":"approved","version":comparison["accepted"]["version"],
                            "outcome":accepted["outcome"],"conditions":accepted["conditions"],
                            **{key:comparison[key] for key in ("protected","excluded","open_questions")}}
                if include_citations and comparison.get("verified_cited_passages"):
                    citations = {"state":"verified","passages":comparison["verified_cited_passages"]}
            elif comparison["state"] == "baseline_needs_review":
                # The baseline resolver also uses this state for invalid
                # authority. Confirm the case has owner-visible history
                # before exposing even that a decision was recorded.
                history = approval_owner("read_baseline_history",
                                         {"product":active["product"],"case_id":case_id})
                if history.get("state") == "approval_history":
                    decision = {"state":"needs_review"}
                    # A linked correction is a reason to ask, not proof that
                    # the policy changed. Expose only the reason, never source
                    # content or receipt identifiers on Home.
                    if include_attention_reason and comparison.get("source_correction") is not None:
                        decision["reason"] = "linked_source_correction"
                    citations = {"state":"needs_review"}
            live = draft_action(workspace, "read_draft",
                                {"mode":"latest_saved","product":active["product"],"draft":active["draft"]})
            if live.get("state") != "draft" or live["record"] != active:
                return {"state":"unavailable"}
        return {"state":"overview", "scope":scope, "focus":draft, "decision":decision,
                **({"citation_coverage":citations} if include_citations else {}),
                **project((), active["product"], value["request"])}
    except (OSError, sqlite3.Error, ValueError):
        return {"state":"unavailable"}
