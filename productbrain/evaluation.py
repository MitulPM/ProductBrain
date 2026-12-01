"""Compare retrieval modes on the same synthetic sources and gold questions."""

import hashlib
import json
import platform
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from .retrieval import ENCODER, EVIDENCE_LIMIT, MODES

DATA = Path(__file__).resolve().parent / "fixtures"
if not DATA.is_dir():
    DATA = Path(__file__).resolve().parent.parent / "data"
FIXTURES = ("reference", "update", "gold")


def load_fixtures():
    raw = {name: (DATA / f"{name}.json").read_bytes() for name in FIXTURES}
    data = {name: json.loads(value) for name, value in raw.items()}
    hashes = {name: hashlib.sha256(value).hexdigest() for name, value in raw.items()}
    return data, hashes


def _score_case(store, records, case, mode, snapshot):
    started = perf_counter()
    response = store.query(case["question"], mode=mode, as_of=case.get("as_of"))
    elapsed = (perf_counter() - started) * 1000

    evidence = response["evidence"]
    ranked = [item["source_id"] for item in evidence]
    expected_spans = {
        (ref["source_id"], ref["span_id"], ref["locator"], ref["quote_sha256"])
        for ref in case["required_source_spans"]
    }
    expected = {ref[0] for ref in expected_spans}
    matching_ranks = {
        rank: item["source_id"] for rank, item in enumerate(evidence, 1)
        if (item["source_id"], item["span_id"], item["locator"],
            hashlib.sha256(item["quote"].encode()).hexdigest()) in expected_spans
    }
    relevant = set(matching_ranks.values())
    first_match = min(matching_ranks, default=None)
    citation_matches = 0
    for item in evidence:
        stored = store.source(item["source_version_id"])
        citation_matches += bool(
            stored and stored["id"] == item["source_id"]
            and stored["id"] in records
            and item["quote"] == stored["text"] == records[stored["id"]]["text"]
            and item["locator"] == "$.text" and item["span_id"] == "text"
        )
    cutoff = case.get("as_of")
    future_or_undated = [
        item for item in ranked
        if item not in records or not records[item]["date"] or records[item]["date"] > cutoff
    ] if cutoff else []
    status_matches = response["status"] == case["expected_status"]
    temporal_correct = None
    if cutoff or case["scenario"] == "S6":
        temporal_correct = (
            expected.issubset(relevant)
            and not future_or_undated
            and not (set(ranked) & set(case.get("forbidden_source_ids", [])))
        )

    return {
        "id": case["id"],
        "scenario": case["scenario"],
        "snapshot": snapshot,
        "mode": mode,
        "question": case["question"],
        "as_of": cutoff,
        "gold_source_ids": sorted(expected),
        "ranked_evidence": evidence,
        "recall_at_k": len(relevant) / len(expected) if expected else None,
        "precision_at_k": len(relevant) / EVIDENCE_LIMIT if expected else None,
        "reciprocal_rank": (1 / first_match if first_match else 0.0) if expected else None,
        "citation_matches": citation_matches,
        "citation_count": len(evidence),
        "status_matches": status_matches,
        "status": response["status"],
        "expected_status": case["expected_status"],
        "historical_temporal_correct": temporal_correct,
        "future_or_undated_evidence": future_or_undated,
        "missing_gold_source_ids": sorted(expected - relevant),
        "context_bytes": len(json.dumps(response, ensure_ascii=False).encode()),
        "latency_ms": elapsed,
        "retrieval_metadata": response.get("retrieval_metadata", {}),
    }


def _optional_mean(rows, key):
    values = [row[key] for row in rows if row[key] is not None]
    return mean(values) if values else None


def _summary(rows):
    citations = sum(row["citation_count"] for row in rows)
    return {
        "queries": len(rows),
        "recall_at_k": _optional_mean(rows, "recall_at_k"),
        "precision_at_k": _optional_mean(rows, "precision_at_k"),
        "mrr": _optional_mean(rows, "reciprocal_rank"),
        "citation_correctness": sum(row["citation_matches"] for row in rows) / citations if citations else None,
        "status_accuracy": _optional_mean(rows, "status_matches"),
        "historical_temporal_accuracy": _optional_mean(rows, "historical_temporal_correct"),
        "median_context_bytes": median(row["context_bytes"] for row in rows),
        "median_latency_ms": median(row["latency_ms"] for row in rows),
        "provider_api_cost_usd": 0,
    }


def _ingest_snapshot(store, records):
    result = store.ingest(records)
    if result["status"] != "ok" or result["imported"] != len(records):
        raise ValueError("Evaluation requires an empty store and valid fixture imports")


def evaluate(store):
    """Ingest fixtures into a fresh benchmark store and return machine-readable measurements."""
    fixtures, hashes = load_fixtures()
    baseline = fixtures["reference"]
    update = fixtures["update"]
    gold = fixtures["gold"]
    historical = next(case for case in gold if case["scenario"] == "S1")
    current = next(case for case in gold if case["scenario"] == "S6")
    pre_update_current = {
        **current,
        "id": "current-login-before-update",
        "required_source_spans": historical["required_source_spans"],
        "forbidden_source_ids": ["login-reversal"],
    }

    if store.history():
        raise ValueError("Evaluation requires an empty store")
    _ingest_snapshot(store, baseline)
    records = {row["id"]: row for row in baseline}
    results = [
        _score_case(store, records, case, mode, "before-update")
        for mode in MODES for case in (historical, pre_update_current)
    ]
    _ingest_snapshot(store, update)
    records.update({row["id"]: row for row in update})
    results.extend(
        _score_case(store, records, case, mode, "after-update")
        for mode in MODES for case in gold
    )
    return {
        "schema_version": "1.0",
        "synthetic": True,
        "environment": {"python": platform.python_version(), "system": platform.system()},
        "fixture_sha256": hashes,
        "settings": {
            "modes": list(MODES),
            "context_budget": {"evidence_limit": EVIDENCE_LIMIT},
            "encoder": ENCODER,
            "gold_unit": "exact corpus text span, one span per source",
            "seed": None,
            "generation": "extractive and local",
        },
        "limitations": [
            "Small controlled corpus with curated edges and no held-out set.",
            "Latency measures local query wall time and varies with the environment.",
            "Citation correctness checks exact quote roundtrip and does not establish real-world truth.",
            "Temporal accuracy measures required evidence and exclusion rules.",
            "No independent human adjudication of answer points or forbidden assertions.",
            "Provider API cost excludes local compute.",
        ],
        "summary": {
            mode: _summary([row for row in results if row["mode"] == mode]) for mode in MODES
        },
        "results": results,
    }
