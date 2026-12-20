"""PRB-083: fixed, synthetic, readonly SQL/JSON profile. Writes only stdout."""
import argparse
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.python import dependency_impact as impact
from engine.python.dependency_impact_fixture import APRIL, FOREIGN, PRODUCT, seeded
from engine.python.history_clock import Assertion, History
from engine.python.scoped_relations import Endpoint

LIMITS = impact.Limits(width=12, depth=3, edges=48)
SEED_SIZES = (1024, 8192)
ROOT = Endpoint("fixture-profile-hub","r1")
WARMUP = 5


class MeteredCursor(sqlite3.Cursor):
    def _meter(self, operation, *args):
        db=self.connection
        if not db.measuring:
            return operation(*args)
        start=perf_counter_ns()
        try:
            return operation(*args)
        finally:
            db.sqlite_ns+=perf_counter_ns()-start

    def execute(self, statement, parameters=()):
        db=self.connection
        if db.measuring:
            db.calls+=1
            if db.plan_query is None and "relation_edges e INDEXED BY relations_in" in statement:
                db.plan_query=statement,parameters
        return self._meter(super().execute,statement,parameters)

    def fetchone(self):
        return self._meter(super().fetchone)

    def fetchall(self):
        return self._meter(super().fetchall)


class MeteredDB(sqlite3.Connection):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.measuring=False
        self.calls=self.sqlite_ns=0
        self.plan_query=None

    def execute(self,statement,parameters=()):
        return self.cursor(factory=MeteredCursor).execute(statement,parameters)


def ns_summary(samples):
    values=sorted(samples)
    return {"p50_ms":round(statistics.median(values)/1e6,4),
            "p95_ms":round(values[math.ceil(.95*len(values))-1]/1e6,4),
            "max_ms":round(values[-1]/1e6,4)}


@contextmanager
def meter_json_budget():
    totals={"ns":0,"calls":0}
    original=impact._json_size
    def measured(value):
        start=perf_counter_ns()
        try:
            return original(value)
        finally:
            totals["ns"]+=perf_counter_ns()-start
            totals["calls"]+=1
    impact._json_size=measured
    try:
        yield totals
    finally:
        impact._json_size=original


def extend(db, count):
    relations, _, evidence, query = seeded(db)
    history=History(db,clock=lambda:APRIL)
    proof=evidence.ingest(PRODUCT,"hub-proof.txt",b"Fictional access control only.\n")
    foreign_proof=evidence.ingest(FOREIGN,"unavailable.txt",b"Foreign fixture proof.\n")
    db.execute("BEGIN")
    def node(product,identity,cohort="pilot"):
        endpoint=Endpoint(identity,"r1")
        relations.node(product,endpoint,cohort,"april")
        return endpoint
    def link(product,source,target,edge,reference,cohort="pilot"):
        relations.link(product,edge,source,target,"DEPENDS_ON",reference)
        history.append(Assertion(product,edge,"fixture-r1",cohort,reference,APRIL,None,"open"))
    node(PRODUCT,ROOT.identity)
    node(FOREIGN,ROOT.identity)
    link(FOREIGN,node(FOREIGN,"fixture-foreign"),ROOT,"foreign-impact-profile",foreign_proof)
    link(PRODUCT,node(PRODUCT,"fixture-private","internal"),ROOT,"private-limit-profile",proof,"internal")
    for index in range(count):
        endpoint=node(PRODUCT,f"fixture-pilot-{index:05d}")
        link(PRODUCT,endpoint,ROOT,f"fixture-hub-edge-{index:05d}",proof)
        if index==0:
            link(PRODUCT,ROOT,endpoint,"fixture-cycle",proof)
        if index<10:
            for child in range(2):
                leaf=node(PRODUCT,f"fixture-branch-{index:02d}-{child}")
                link(PRODUCT,leaf,endpoint,f"fixture-branch-edge-{index:02d}-{child}",proof)
    db.commit()
    db.execute("PRAGMA query_only=ON")
    return relations,history,evidence,replace(query,graph_snapshot=relations.generation(PRODUCT))


def profile(count,rounds):
    with closing(sqlite3.connect(":memory:",isolation_level=None,factory=MeteredDB)) as db:
        start=perf_counter_ns()
        relations,history,evidence,query=extend(db,count)
        seed_ms=round((perf_counter_ns()-start)/1e6,3)
        def traverse(**kwargs):
            return impact.trace(relations,history,evidence,query,ROOT,limits=LIMITS,**kwargs)
        def pages():
            cursor=None
            seen=[]
            for _ in range(3):
                page=relations.page(PRODUCT,"pilot",ROOT,direction="in",snapshot=query.graph_snapshot,after=cursor,limit=24)
                assert page["snapshot"]==query.graph_snapshot and len(page["edges"])==24 and page["next"] is not None
                seen.extend(row["edge"] for row in page["edges"])
                cursor=page["next"]
            assert len(seen)==len(set(seen))==72 and "foreign-impact-profile" not in seen and "private-limit-profile" not in seen
            return tuple(seen)
        exact=traverse()
        sample_paths=exact["paths"]
        wire=json.dumps(exact,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        fixed_path_keys=tuple(tuple(hop["edge"] for hop in path["hops"]) for path in sample_paths)
        assert len(fixed_path_keys)==len(set(fixed_path_keys))
        assert exact["cycle"] and exact["partial"] and exact["edges_examined"]<=LIMITS.edges
        assert len(wire)==exact["payload_bytes"] and len(wire)<=LIMITS.payload_bytes
        assert any(x["reason"]=="fanout" for x in exact["omitted_frontier"]) and "private-limit-profile" not in wire.decode()
        assert "foreign-impact-profile" not in wire.decode() and "fixture-foreign" not in wire.decode()
        assert impact.trace(relations,history,evidence,replace(query,graph_snapshot=query.graph_snapshot-1),ROOT)=={
            "state":"stale","refresh_required":True,
        }
        # Existing cooperative wall gate only: after the first clock read no
        # path-page query is entered. This is not interruption of a running SQL statement.
        clock=iter((0.0,1.0))
        timed_out=traverse(clock=lambda: next(clock,1.0))
        assert timed_out["partial"] and timed_out["edges_examined"]==0 and not timed_out["paths"]
        assert any(item["reason"]=="wall_time" for item in timed_out["omitted_frontier"])
        direct=traverse(inferred_enabled=False)
        assert direct["state"]=="direct_only" and not direct["paths"] and bool(direct["direct_relations"])

        series={label:[] for label in ("engine_trace","trace_sqlite","trace_internal_json_budget",
                                       "wire_encode","keyset_scoped_read","keyset_sqlite")}
        expected_pages=pages()
        for index in range(WARMUP+rounds):
            db.calls=db.sqlite_ns=0
            db.measuring=True
            with meter_json_budget() as budget:
                start=perf_counter_ns()
                result=traverse()
                trace_ns=perf_counter_ns()-start
            db.measuring=False
            trace_sql, trace_calls = db.sqlite_ns, db.calls
            start=perf_counter_ns()
            payload=json.dumps(result,ensure_ascii=False,separators=(",",":")).encode("utf-8")
            wire_ns=perf_counter_ns()-start
            assert payload==wire, "Trace output changed; do not compare unmatched outputs."
            db.calls=db.sqlite_ns=0
            db.measuring=True
            start=perf_counter_ns()
            current_pages=pages()
            pages_ns=perf_counter_ns()-start
            db.measuring=False
            assert current_pages==expected_pages
            if index>=WARMUP:
                for name,value in zip(series,(trace_ns,trace_sql,budget["ns"],wire_ns,pages_ns,db.sqlite_ns),strict=True):
                    series[name].append(value)

        sql,params=db.plan_query
        plan=[row[3] for row in db.execute("EXPLAIN QUERY PLAN "+sql,params).fetchall()]
        assert any("relations_in" in entry for entry in plan)
        labels={ROOT:("Access rule","Rule")}
        for path in sample_paths:
            for hop in path["hops"]:
                for endpoint in (hop["source"],hop["target"]):
                    address=type(ROOT)(**endpoint)
                    labels.setdefault(address,(address.identity,"Outcome"))
        return {
            "scope":"synthetic, readonly in-memory SQLite and actual PRB-049 trace",
            "authorized_hub_edges":count, "seed_ms":seed_ms, "rounds":rounds, "warmup":WARMUP,
            "environment":{"python":platform.python_version(),"sqlite":sqlite3.sqlite_version,"arch":platform.machine()},
            "fixed_trace_paths":len(sample_paths),"fixed_trace_edges_examined":exact["edges_examined"],
            "fixed_trace_evidence_bytes":exact["evidence_bytes"],"fixed_trace_wire_bytes":len(wire),
            "fixed_trace_sql_statements":trace_calls,"fixed_trace_internal_json_calls":budget["calls"],
            "fixed_keyset_page_edges":len(expected_pages),"fixed_keyset_sql_statements":db.calls,
            "query_plan":plan,"timings":{key:ns_summary(samples) for key,samples in series.items()},
            "checks":{"cycle":True,"bounded":True,"stale_refused":True,"cooperative_wall_cutoff":True,"direct_retained":True},
            # Only this disposable payload feeds the exact same Node/UI projections.
            "loader":{"wire":wire.decode("utf-8"),"root":asdict(ROOT),
                      "labels":[[asdict(address),name,kind] for address,(name,kind) in labels.items()]},
        }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub",type=int,choices=SEED_SIZES,action="append")
    parser.add_argument("--rounds",type=int,default=100)
    args=parser.parse_args()
    if not 5<=args.rounds<=250:
        parser.error("Rounds must be between 5 and 250.")
    for size in dict.fromkeys(args.hub or SEED_SIZES):
        print(json.dumps(profile(size,args.rounds),ensure_ascii=False,separators=(",",":")),flush=True)


if __name__=="__main__":
    main()
