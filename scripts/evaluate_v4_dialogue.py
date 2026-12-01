"""Measure retrieval on independently labeled dialogue-workflow documents."""

import hashlib
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from productbrain.context import with_paths
from productbrain.migrations import migrate
from productbrain.proposals import review, validate
from productbrain.semantic import SemanticUnavailable
from productbrain.store import Store

DATA = Path(__file__).resolve().parents[1] / "data"


def run():
    gold = json.loads((DATA / "v4-dialogue-gold.json").read_text())
    proposal = json.loads((DATA / "v4-dialogue-proposal.json").read_text())
    sources = {row["id"]: row for row in proposal["sources"]}
    snapshots = all(
        hashlib.sha256((DATA / "v4-dialogue-holdout" / row["relative_path"]).read_bytes()).hexdigest()
        == row["sha256"] for row in sources.values()
    )
    result = {"synthetic": True, "dataset": "beaconboard-v1",
              "snapshot_checks": snapshots, "modes": {}, "agent_findings": {}}
    if not snapshots or validate(proposal)["status"] != "ok":
        raise ValueError("The blind proposal failed exact evidence verification")
    result["agent_findings"]["relations"] = [{
        "type": edge["type"], "status": edge["epistemic_status"],
        "paths": sorted({sources[ref["source_id"]]["relative_path"] for ref in edge["evidence"]}),
    } for edge in proposal["relations"]]
    result["agent_findings"]["ambiguous_entity_count"] = sum(
        entity["name"].casefold() == "beacon" for entity in proposal["entities"]
    )
    with TemporaryDirectory() as folder:
        path = Path(folder) / "dialogue.sqlite3"
        store = Store(path)
        receipt = review(store, proposal)
        if receipt["status"] != "ok":
            raise ValueError("The reviewed blind proposal failed to apply")
        result["agent_findings"]["projections"] = receipt["imported"]
        result["agent_findings"]["replay"] = review(store, proposal)["status"]
        migrate(path, Path(folder) / "before.sqlite3")
        for mode in ("keyword", "vector", "graph", "temporal_graph", "semantic"):
            cases = []
            try:
                for case in gold["checks"]:
                    start = perf_counter()
                    response = with_paths(store.query(case["question"], mode, case.get("as_of")))
                    elapsed = (perf_counter() - start) * 1000
                    paths = list(dict.fromkeys(item.get("relative_path") for item in response["evidence"]))
                    cases.append({
                        "question": case["question"], "status": response["status"], "ranked_paths": paths,
                        "passed": (case.get("status", response["status"]) == response["status"]
                                   and set(case.get("expect", [])) <= set(paths)
                                   and not set(case.get("exclude", [])) & set(paths)),
                        "citation_roundtrip": all(store.source(item["source_version_id"])["text"] == item["quote"]
                                                    for item in response["evidence"]),
                        "graph_paths": len(response["graph_paths"]), "elapsed_ms": elapsed,
                    })
            except SemanticUnavailable as error:
                result["modes"][mode] = {"unavailable": str(error)}
            else:
                result["modes"][mode] = {"passed": sum(row["passed"] for row in cases),
                                         "cases": cases,
                                         "median_ms": median(row["elapsed_ms"] for row in cases)}
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
