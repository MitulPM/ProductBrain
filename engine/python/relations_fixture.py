"""Installed boundary scenario for scoped relationships; not a live catalog."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file
    from .scoped_relations import Endpoint, PREDICATES, Relations
else:
    from evidence_api import _private_file
    from scoped_relations import Endpoint, PREDICATES, Relations

FILENAME = "relations-smoke-v1.sqlite3"
ROOT, BILLING, INTERNAL = [Endpoint(k,"v1") for k in ("guest-access","paid-seat","internal")]
LIMIT = 6


def _fixtures(db, links):
    db.execute("BEGIN IMMEDIATE")
    with db:
        if links.exact("relay", "pilot", "seat-impact") is not None:
            return
        for key, item, cohort, validity in (
            ("relay",ROOT,"all","april"), ("relay",BILLING,"pilot","april"),
            ("relay",INTERNAL,"internal","april"), ("other",ROOT,"all","april"),
            ("other",BILLING,"pilot","april"),
        ):
            links.node(key,item,cohort,validity)
        links.link("relay","seat-impact",ROOT,BILLING,"DEPENDS_ON","trial#bill")
        links.link("relay","dependency-return",BILLING,ROOT,"DEPENDS_ON","trial#guest")
        links.link("relay","disagreement",ROOT,BILLING,"CONTRADICTS","report#objection")
        links.link("relay","private",ROOT,INTERNAL,"AFFECTS","private#text")
        links.link("other","foreign",ROOT,BILLING,"AFFECTS","foreign#text")
        for i in range(180):
            node = Endpoint(f"hub-{i:03d}","v1")
            links.node("relay",node,"pilot","april")
            links.link("relay",f"edge-{i:03d}",ROOT,node,"AFFECTS",f"report#{i}")


def action(workspace, phase, *, enabled=False):
    if not enabled or phase not in ("trace","reopen"):
        return {"state":"unavailable"}
    try:
        path = _private_file(Path(workspace), FILENAME)
        if phase == "reopen" and not path.exists():
            return {"state":"unavailable"}
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            links = Relations(db)
            if phase == "trace":
                _fixtures(db, links)
            queries = []
            db.set_trace_callback(queries.append)
            first = links.page("relay","pilot",ROOT,limit=LIMIT)
            out_sql = queries[-1]
            reverse = links.page("relay","pilot",BILLING,direction="in")
            in_sql = queries[-1]
            db.set_trace_callback(None)
            if not first["next"]:
                return {"state":"unavailable"}
            second = links.page("relay","pilot",ROOT,after=first["next"],limit=LIMIT)
            out_plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + out_sql)]
            in_plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + in_sql)]
            trail = links.trace("relay","pilot",ROOT,width=LIMIT)
            exact = links.exact("relay","pilot","seat-impact")
            off = links.page("relay","pilot",ROOT,enabled=False)
            return {
                "state":"relations_fixture", "predicate_count":len(PREDICATES),
                "first":[r["edge"] for r in first["edges"]],
                "second":[r["edge"] for r in second["edges"]],
                "cycle":trail["revisited"], "truncated":trail["truncated"] and second["next"] is not None,
                "receipt":trail["paths"][0]["receipt"],
                "nodes_unique":len(set(p["node"] for p in trail["paths"])) == len(trail["paths"]),
                "reverse":reverse["edges"][0]["reverse_label"],
                "conflict":reverse["edges"][1]["relation_kind"],
                "overlap":reverse["edges"][1]["overlap"],
                "indexes":[any("SEARCH e USING INDEX relations_out" in row for row in out_plan),
                           any("SEARCH e USING INDEX relations_in" in row for row in in_plan)],
                "scoped":links.exact("relay","pilot","private") is None and
                         links.exact("relay","pilot","foreign") is None,
                "exact_after_disable":off["state"] == "expansion_off" and
                                      exact is not None and exact["evidence"] == "trial#bill",
            }
    except (OSError, ValueError, sqlite3.Error, IndexError):
        return {"state":"unavailable"}
