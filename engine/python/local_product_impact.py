"""Exact owner-only Product Diff review inputs, never impact findings."""
import json
import sqlite3

if __package__:
    from .local_approval_store import _hex, InvalidApproval
    from .local_product_diff import read_local_product_diff
    from .relationship_owner import RelationshipOwner
else:
    from local_approval_store import _hex, InvalidApproval
    from local_product_diff import read_local_product_diff
    from relationship_owner import RelationshipOwner

_UNAVAILABLE={"state":"unavailable"}


def action(owner, request):
    if type(request) is not dict or set(request)!={"product","draft","case_id","revision","receipt","baseline_receipt"}:
        return _UNAVAILABLE
    try:
        expected=_hex(request["baseline_receipt"])
        bound={k:v for k,v in request.items() if k!="baseline_receipt"}
        def diff():return read_local_product_diff(owner.root,owner,bound)
        original=diff()
        if original.get("state")!="draft_comparison" or original["accepted"]["receipt"]!=expected:
            return _UNAVAILABLE
        anchor={"product":bound["product"],"case_id":bound["case_id"]}
        history=owner("read_historical_decision",{**anchor,"receipt":expected})
        if history.get("state")!="historical_decision" or any(history[k]!=v for k,v in anchor.items()) or history["receipt"]!=expected:
            return _UNAVAILABLE
        relations=RelationshipOwner(owner)
        view=relations("prepare_relationship_view",{**anchor,"baseline_receipt":expected})
        links=[]
        page_query=None
        page=None
        coverage="unavailable"
        if view.get("state")=="relationship_view":
            page_query={"scope":view["scope"],"root":view["root"],"limit":4,"cursor":None}
            page=relations("read_relationship_page",page_query)
            if page.get("state")=="relationship_page" and page.get("mode")=="direct_only":
                nodes={node["id"]:node["label"] for node in page["nodes"]}
                coverage="bounded_partial" if page["incomplete"] else "direct_checked"
                for path in page["paths"]:
                    edge,=path["hops"]
                    side=path["direction"]
                    here,peer=(edge["from"],edge["to"]) if side=="outgoing" else (edge["to"],edge["from"])
                    case_id,baseline=json.loads(peer)
                    _hex(case_id);_hex(baseline)
                    if here!=view["root"] or case_id==anchor["case_id"]:
                        return _UNAVAILABLE
                    pin=relations("read_relationship_citation",{"scope":view["scope"],"root":view["root"],"receipt":edge["id"]})
                    if pin.get("state")!="relationship_citation" or pin["receipt"]!=edge["id"] or pin["proof"]["reference"]!=edge["citation"]:
                        return _UNAVAILABLE
                    links.append({"receipt":edge["id"],"direction":side,"case_id":case_id,"name":nodes[peer],
                                  "wording":edge["wording"],"source":pin["proof"]})
                if relations("read_relationship_page",page_query)!=page:
                    return _UNAVAILABLE
        if diff()!=original or owner("read_historical_decision",{**anchor,"receipt":expected})!=history:
            return _UNAVAILABLE
        return {"state":"product_impact_basis","scope":request,"proposal":original["outcomes"][0],
                "protected":original["protected"],"excluded":original["excluded"],"questions":original["open_questions"],
                "baseline_sources":history["citations"][:4],"baseline_sources_partial":len(history["citations"])>4,
                "direct_links":links,"link_coverage":coverage,"unaffected":"not_established"}
    except (InvalidApproval,KeyError,TypeError,ValueError,LookupError,OSError,sqlite3.Error):
        return _UNAVAILABLE
