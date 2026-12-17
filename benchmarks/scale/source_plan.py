"""Measure exact source planning on verified PB-012 fixture backgrounds."""

import argparse
import json
import platform
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from productbrain import entity_lookup, identity_resolution, migrations, source_plan
from productbrain.review_v2 import ReviewSession
from productbrain.workbench_knowledge import read
from productbrain.store import Store

from .resolve import stage3
from .run import HERE, TIERS, measure, require


def benchmark(tier, directory, samples):
    path = directory / "workspace.sqlite3"
    manifest = stage3(path, directory, tier, None)
    migrations.migrate(path, directory / "pre-v5.sqlite3")
    store = Store(path)
    file = HERE.parents[1] / "contracts/examples/proposal-v2-minimal.json"
    raw = file.read_bytes()
    fixture = json.loads(raw)
    session = ReviewSession(path)
    preview = session.preview(raw, create_product=True)
    receipt = session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)
    original = fixture["sources"][0]["content"]
    revised = original.replace("connector is verified", "connector is approved") + "\nSurvey underway.\n"
    larger = revised + "".join(f"Study result {i}: approval routes varied by segment.\n" for i in range(3000))
    pathological = "".join("Different\n" if i % 2 else "Repeated\n" for i in range(10_001))
    evidence_id = receipt["evidence_ids"]["evidence-D030"]
    parameters = {"product": "relay", "source_id": "D030", "version_id": "D030"}
    operations = {}
    for name, content, status in (
        ("unchanged", original, "unchanged"), ("small", revised, "revised"),
        ("larger", larger, "revised"), ("line_limit", pathological, "revised"),
    ):
        operation = lambda: source_plan.plan(path, {**parameters, "content": content})
        value = operation()
        row = measure(operation, samples, lambda result: require(result == value and result["status"] == status))
        row.update(incoming_bytes=len(content.encode()), lines=len(content.splitlines()),
                   changed_ranges=len(value["changes"]), references=len(value["references"]),
                   links=sum(len(ref["knowledge"]) for ref in value["references"]),
                   limits=value["limits"], output_bytes=len(json.dumps(value, ensure_ascii=False).encode()))
        operations[name] = row

    _, codes, _ = source_plan.ranges(original, revised)
    with entity_lookup.snapshot(path, "relay") as reader:
        def impact():
            return source_plan._impact(reader, "D030", original, revised, codes,
                                       identity_resolution._cutoff(None), False, [], historical=False)

        operations["direct_impact"] = measure(
            impact, samples, lambda output: require(output[0]["evidence_id"] == evidence_id
                                                    and output[0]["classification"] == "affected"))

    repeated_before = "start before\n" + "repeat\n" * 3000 + "end before\n"
    repeated_after = "start after\n" + "repeat\n" * 3000 + "end after\n"
    for label, operation in (
        ("adversarial_diff", lambda: source_plan.ranges(repeated_before, repeated_after)),
        ("diff", lambda: source_plan.ranges(original, revised)),
        ("indexed_source", lambda: read(store, "source", {"product":["relay"],"version":["D030"]})),
        ("exact_citation", lambda: read(store, "passage", {"product":["relay"],"evidence":[evidence_id]})),
    ):
        expected = operation()
        operations[label] = measure(operation, samples, lambda result: require(result == expected))

    with sqlite3.connect(path) as db:
        plans = {label: [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, args)]
                 for label, sql, args in (
                     ("source", "SELECT content FROM knowledge_source_versions WHERE product_id=? AND version_id=?",
                      ("relay", "D030")),
                     ("passages", "SELECT evidence_id FROM knowledge_passages INDEXED BY knowledge_passages_version "
                                  "WHERE product_id=? AND version_id=? LIMIT 65", ("relay", "D030")),
                     ("links", "SELECT revision_id FROM knowledge_revision_evidence INDEXED BY knowledge_revision_by_evidence "
                               "WHERE product_id=? AND evidence_id=? LIMIT 129", ("relay", evidence_id)),
                 )}
    return {"tier": tier, "manifest": manifest, "platform": platform.platform(), "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version, "background": "PB-012 migrated legacy plus reviewed Relay sample",
            "storage": str(directory.parent), "schema": 5, "plans": plans, "operations": operations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=20)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("Use at least one sample")
    with TemporaryDirectory(prefix="source-plan-") as directory:
        result = benchmark(args.tier, Path(directory), args.samples)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
