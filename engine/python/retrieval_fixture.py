"""Disposable scope and page-failure probe, with reproducible local measurements."""
from base64 import b64encode
from contextlib import closing
from math import ceil
from pathlib import Path
import sqlite3
from time import perf_counter_ns

if __package__:
    from .evidence_api import _private_file, action as evidence
    from .scoped_retrieval import Retrieval, Scope, next_page
else:
    from evidence_api import _private_file, action as evidence
    from scoped_retrieval import Retrieval, Scope, next_page

FILENAME = "retrieval-smoke-v1.sqlite3"
SCOPE = Scope("relay","pilot","comment")
QUESTIONS = (("paid seat","no-seat"),("retain edit","keep-editor"),("enterprise exclusion","enterprise"))
COLD_RUNS, WARM_RUNS = 12, 36


def p95(values):
    return round(sorted(values)[ceil(len(values)*.95)-1] / 1_000_000,3)


def _sample(index, mode, visits):
    times, correct = [], 0
    for i in range(visits):
        query,gold = QUESTIONS[i % len(QUESTIONS)]
        started = perf_counter_ns()
        hits = index(query)
        times.append(perf_counter_ns()-started)
        correct += any(hit["key"] == gold for hit in hits)
    return {"mode":mode,"queries":visits,"recall_at_3":correct/visits,"p95_ms":p95(times)}


def action(workspace):
    try:
        path = _private_file(Path(workspace),FILENAME)
        with closing(sqlite3.connect(path,isolation_level=None)) as db:
            search = Retrieval(db)
            if search.exact(SCOPE,"no-seat") is None:
                result = evidence(workspace,"add_evidence",{"caption":"Rule.md","replaces":None,
                    "bytes":b64encode(b"Guest comments never create a paid seat.\r\n").decode("ascii")})
                if result["state"] != "added":
                    return {"state":"unavailable"}
                ref = result["reference"]
                db.execute("BEGIN IMMEDIATE")
                with db:
                    search.add(SCOPE,"no-seat","r2",ref,"Guest comments never create a paid seat")
                    search.add(SCOPE,"keep-editor","r3","editor#text","retain edit rights for paid editors")
                    search.add(SCOPE,"enterprise","r4","enterprise#text","enterprise exclusion requires review")
                    for n in range(200):
                        search.add(SCOPE,f"extra-{n:04}","r1",f"other-{n}#text","seasonal trial eligibility")
                        search.add(Scope("foreign","pilot","comment"),str(n),"foreign","foreign#text",
                                   "paid seat retain edit enterprise exclusion " * 10)
                        search.add(Scope("relay","pilot","bill"),str(n),"billing","billing#text",
                                   "paid seat retain edit enterprise exclusion " * 10)
            warm = _sample(lambda q:search.find(SCOPE,q,limit=3)["hits"],"warm",WARM_RUNS)
            first = search.find(SCOPE,"seasonal trial",limit=4)
            timestamp = perf_counter_ns()
            retained = {**first,"timestamp":timestamp}
            def failed_provider(_):
                raise OSError("Synthetic page-two provider failure")
            def must_not_fetch(_):
                raise AssertionError("Cancelled work reached the provider.")
            failure = next_page(retained,failed_provider)
            cancelled = next_page(retained,must_not_fetch,cancelled=True)
            reopened = search.find(SCOPE,"seasonal trial",limit=4)
            second = next_page(retained,lambda cursor:search.find(SCOPE,"seasonal trial",limit=4,after=cursor))
            cut = Retrieval(db,index=False)
            anchor = cut.exact(SCOPE,"no-seat")
            cit = evidence(workspace,"read_evidence",{"reference":anchor["passage"],"start_line":1,"end_line":1})
            limited = search.find(SCOPE,"paid seat",limit=1)["hits"]
            evidence_check = cit["state"] == "passage" and limited[0]["passage"] == anchor["passage"]
            graph_check = not {r["key"] for r in first["hits"]} & {r["key"] for r in second["hits"]}
            disable = cut.find(SCOPE,"paid seat")["state"] == "index_disabled"
        def cold(q):
            with closing(sqlite3.connect(path)) as db:
                also = Retrieval(db)
                return also.find(SCOPE,q,limit=3)["hits"]
        cold_sample = _sample(cold,"fresh_connection",COLD_RUNS)
        return {"state":"retrieval_fixture","metrics":[cold_sample,warm],"bytes":path.stat().st_size,
                "scope":limited[0]["key"] == "no-seat", "exact":evidence_check and disable,
                "paging":graph_check and reopened["hits"] == first["hits"],
                "interrupted":failure["state"] != "results" and cancelled["state"] != "results"
                               and failure["previous"] == cancelled["previous"] == retained
                               and retained["timestamp"] == timestamp}
    except (OSError, ValueError, TypeError, KeyError, IndexError, sqlite3.Error):
        return {"state":"unavailable"}
