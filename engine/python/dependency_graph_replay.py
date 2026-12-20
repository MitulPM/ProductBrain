"""Packaged synthetic graph proof; no durable SQLite or workspace access."""
from contextlib import closing
from dataclasses import replace
import sqlite3

if __package__:
    from .dependency_impact import Limits, trace
    from .dependency_impact_fixture import BILL, PRODUCT, ROOT, SEAT, seeded
else:
    from dependency_impact import Limits, trace
    from dependency_impact_fixture import BILL, PRODUCT, ROOT, SEAT, seeded


def replay():
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as database:
        relations, history, evidence, query = seeded(database)

        def run(request=query, **kwargs):
            return trace(relations, history, evidence, request, ROOT, **kwargs)

        graph = run(limits=Limits(depth=3))
        if graph.get("state") != "trace":
            raise ValueError("No synthetic dependency trace.")
        bounded = run(limits=Limits(edges=1))
        direct = run(inferred_enabled=False)
        stale = run(replace(query, graph_snapshot=1))
        candidates = [path["node"]["identity"] for path in graph["paths"]]
        sources = {}
        for path in graph["paths"]:
            for hop in path["hops"]:
                citation = hop["reference"]
                proof = evidence.passage(PRODUCT, citation, None, None)
                if proof["reference"] != citation:
                    raise ValueError("Synthetic dependency citation mismatch.")
                sources[citation] = proof["raw"].decode("utf-8")
        checks = {
            "path": candidates == [SEAT.identity, BILL.identity] and graph["paths"][-1]["length"] == 2,
            "cycle": graph["cycle"],
            "bounded": bounded["partial"] and bounded["edges_examined"] == 1,
            "staleRefused": stale == {"state":"stale", "refresh_required":True},
            "directOnly": direct["state"] == "direct_only" and not direct["paths"] and bool(direct["direct_relations"]),
            "exactSources": len(sources) == 2,
        }
        return {"state": "dependency_graph_replay", "trace": graph, "proof": checks, "sources": sources}
