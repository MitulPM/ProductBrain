"""Evaluate a frozen blind proposal independently from the original benchmark."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from productbrain.migrations import migrate
from productbrain.proposals import review
from productbrain.semantic import SemanticUnavailable
from productbrain.store import Store

DATA = Path(__file__).resolve().parents[1] / "data"


def evaluate():
    gold = json.loads((DATA / "v4-heldout-gold.json").read_text())
    bundle = json.loads((DATA / "v4-heldout-proposal.json").read_text())
    with TemporaryDirectory() as directory:
        path = Path(directory) / "benchmark.sqlite3"
        store = Store(path)
        receipt = review(store, bundle)
        if receipt["status"] != "ok":
            raise ValueError("Held-out proposal was rejected")
        migrate(path, Path(directory) / "backup.sqlite3")
        results = {}
        for mode in ("keyword", "vector", "graph", "temporal_graph", "semantic"):
            cases = []
            try:
                for case in gold["questions"]:
                    response = store.query(case["question"], mode, case.get("as_of"))
                    selected = response["evidence"]
                    paths = [item.get("relative_path") for item in selected]
                    exact = all(store.source(item["source_version_id"])["text"] == item["quote"]
                                for item in selected)
                    if "expected_path" in case:
                        success = case["expected_path"] in paths
                    else:
                        success = response["status"] == case["expected_status"]
                    cases.append({"question": case["question"], "passed": success,
                                  "citation_roundtrip": exact, "ranked_paths": paths,
                                  "status": response["status"]})
            except SemanticUnavailable as error:
                results[mode] = {"unavailable": str(error)}
            else:
                results[mode] = {"cases": cases, "passes": sum(case["passed"] for case in cases)}
        return {"synthetic": True, "proposal_id": bundle["proposal_id"],
                "source_count": len(bundle["sources"]), "results": results}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
