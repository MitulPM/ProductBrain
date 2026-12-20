"""Disposable impact qualification using the real relation, history and evidence stores."""
from contextlib import closing
from dataclasses import replace
import sqlite3

if __package__:
    from .dependency_impact import ImpactQuery, Limits, trace
    from .evidence_store import EvidenceStore
    from .history_clock import Assertion, History
    from .scoped_relations import Endpoint, Relations
else:
    from dependency_impact import ImpactQuery, Limits, trace
    from evidence_store import EvidenceStore
    from history_clock import Assertion, History
    from scoped_relations import Endpoint, Relations

PRODUCT = "a" * 32
FOREIGN = "b" * 32
APRIL = "2026-04-01T00:00:00Z"
MID = "2026-04-15T00:00:00Z"
MAY = "2026-05-01T00:00:00Z"
JUNE = "2026-06-01T00:00:00Z"
ROOT, SEAT, BILL = (Endpoint(value, "r1") for value in ("guest-access", "seat-rule", "billing-rule"))


def seeded(db):
    relations, evidence = Relations(db), EvidenceStore(db)
    recorded = APRIL
    history = History(db, clock=lambda: recorded)

    def add(source, target, name, *, product=PRODUCT, scope="pilot", predicate="DEPENDS_ON",
            effective=APRIL, end=None, at=APRIL, proof=None):
        nonlocal recorded
        recorded = at
        if proof is None:
            proof = evidence.ingest(product, name + ".md", ("# Verified fixture relationship\n" + name).encode())
        relations.link(product, name, source, target, predicate, proof)
        with db:
            db.execute("BEGIN")
            history.append(Assertion(product,name,"accepted-r1",scope,proof,effective,end,"fixed" if end else "open"))

    def node(name, *, scope="pilot", window="april", product=PRODUCT):
        endpoint = Endpoint(name, "r1")
        relations.node(product, endpoint, scope, window)
        return endpoint

    for endpoint in (ROOT, SEAT, BILL):
        relations.node(PRODUCT, endpoint, "pilot", "april")
    db.commit()
    add(SEAT, ROOT, "seat-depends-on-guest")
    add(BILL, SEAT, "billing-depends-on-seat")
    add(ROOT, BILL, "cycle")
    add(node("cancel-prejudice"), ROOT, "unrelated-cancellation", predicate="RELATES_TO")
    add(node("internal-policy",scope="internal"), ROOT, "private-limit", scope="internal")
    add(node("may-policy",window="may"), ROOT, "unrelated-scope")
    add(node("known-late"), ROOT, "late-policy", at=MAY)
    add(node("already-expired"), ROOT, "expired-policy", end=MID)
    add(node("validity-unknown"), ROOT, "unknown-policy", effective=None)
    add(node("temporary-revisit"), ROOT, "future-effective", effective=MAY)
    add(node("missing-proof"), ROOT, "missing-proof", proof="f" * 32 + "#text")
    for endpoint in (ROOT, BILL):
        relations.node(FOREIGN, endpoint, "pilot", "april")
    db.commit()
    add(BILL, ROOT, "foreign-impact", product=FOREIGN)
    return relations, history, evidence, ImpactQuery(PRODUCT,"pilot","april",MID,MID)


def exercise():
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        relations, history, evidence, base = seeded(db)
        run = lambda spec=base, **kwargs: trace(relations, history, evidence, spec, ROOT, **kwargs)
        tight = run(limits=Limits(width=1))
        current = run(limits=Limits(depth=3))
        repeated = run(limits=Limits(depth=3))
        direct = run(inferred_enabled=False)
        past = run(replace(base, graph_snapshot=1))
        return {"state":"dependency_impact_fixture",
                "path":[edge["edge"] for edge in current["paths"][-1]["hops"]],
                "positive_candidates":[p["node"]["identity"] for p in current["paths"]],
                "two_hops":current["paths"][-1]["length"],
                "cycle":current["cycle"], "stable":current == repeated, "bounded":tight["partial"],
                "direct_count":len(direct["direct_relations"]), "direct_only":not direct["paths"],
                "stale_refused":past["state"] == "stale",
                "edges_examined":current["edges_examined"], "evidence_bytes":current["evidence_bytes"],
                "payload_bytes":current["payload_bytes"]}
