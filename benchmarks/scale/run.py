"""Run with python -m benchmarks.scale.run TIER OUTPUT.json on Linux."""

import argparse
import cProfile
import json
import math
import os
import platform
import sqlite3
import statistics
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from threading import Event, Thread
from time import perf_counter

from productbrain import evidence, migrations, projection, proposal_v2, review_storage, workbench
from productbrain.review_v2 import ReviewSession
from productbrain.store import Store

from .workload import generate

BASELINE = "605df55b43b7c52028cabe263fe224f84feb0c26"
HERE = Path(__file__).resolve().parent
TIERS = json.loads((HERE / "workloads.json").read_text())


def rss():
    return int(Path("/proc/self/statm").read_text().split()[1]) * PAGE


PAGE = os.sysconf("SC_PAGE_SIZE")


def file_size(path):
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def measure(operation, repetitions, check, *, warm=True, sidecars=()):
    first = None
    if warm:
        start = perf_counter()
        value = operation()
        first = (perf_counter() - start) * 1000
        check(value)
        del value
    starts, peaks, durations, ends, journal_peaks = [], [], [], [], []
    for _ in range(repetitions):
        starts.append(rss())
        peak = [starts[-1]]
        sidecar_peak = 0
        stop = Event()

        def sample():
            nonlocal sidecar_peak
            while not stop.wait(0.005):
                peak[0] = max(peak[0], rss())
                sidecar_peak = max(sidecar_peak, sum(file_size(path) for path in sidecars))

        thread = Thread(target=sample)
        thread.start()
        start = perf_counter()
        try:
            value = operation()
            durations.append((perf_counter() - start) * 1000)
            ends.append(rss())
            peaks.append(max(peak[0], ends[-1]))
        finally:
            stop.set()
            thread.join()
        journal_peaks.append(sidecar_peak)
        check(value)
        del value
    result = dict(samples_ms=durations, first_access_ms=first, median_ms=statistics.median(durations),
                  rss_start=starts, rss_peak_sampled=peaks, rss_end=ends,
                  sidecar_peak_sampled_bytes=journal_peaks)
    if repetitions >= 20:
        result["p95_ms"] = sorted(durations)[math.ceil(repetitions * .95) - 1]
    return result


def require(condition):
    if not condition:
        raise ValueError("Benchmark correctness check failed")


def benchmark(tier, count, report, output, root, profile):
    ops = report["operations"]
    manifest = report["manifest"]

    def run(name, fn, check=lambda _: None, n=count, warm=True):
        report["active_operation"] = name
        save(output, report)
        ops[name] = measure(fn, n, check, warm=warm,
                            sidecars=tuple(Path(str(path) + suffix) for suffix in ("-journal", "-wal", "-shm")))
        save(output, report)

    directory = root / "case"
    directory.mkdir()
    path = directory / "workload.sqlite3"
    initial_rss = rss()
    report["initial_rss_bytes"] = initial_rss
    records, generated = generate(TIERS[tier])
    manifest.update(generated)
    run("initialize_legacy", lambda: Store(path), n=1, warm=False)
    store = Store(path)
    sample_record = records[0]
    batches = len(records)

    def ingest():
        return sum(store.ingest(records[i:i + 500])["imported"] for i in range(0, batches, 500))

    run("legacy_ingest", ingest, lambda result: require(result == batches), 1, False)
    ops["legacy_ingest"]["source_versions_per_second"] = batches * 1000 / ops["legacy_ingest"]["median_ms"]
    del records
    report["legacy_bytes"] = path.stat().st_size
    run("backup_migrate_and_project", lambda: migrations.migrate(path, directory / "legacy-backup.sqlite3"),
        n=1, warm=False)
    with closing(sqlite3.connect(path)) as db:
        version = db.execute("SELECT version_id FROM versions WHERE source_id=? ORDER BY recorded_at LIMIT 1",
                             (sample_record["id"],)).fetchone()[0]
        report["query_plans"] = {
            "source": db.execute("EXPLAIN QUERY PLAN SELECT payload FROM versions WHERE version_id=?", (version,)).fetchall(),
            "history": db.execute("EXPLAIN QUERY PLAN SELECT payload FROM versions ORDER BY recorded_at,rowid").fetchall(),
        }
    report["migrated_bytes"] = path.stat().st_size
    report["migration_backup_bytes"] = (directory / "legacy-backup.sqlite3").stat().st_size

    def rebuild():
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            # Invalidate only the synthetic projection inside the measured transaction.
            db.execute("UPDATE knowledge_projection SET generation=generation+1")
            review_storage.refresh(db)
            return projection.state(db)["status"]

    run("projection_rebuild", rebuild, lambda value: require(value == "current"), 1, False)
    run("legacy_source", lambda: store.source(version),
        lambda row: require(row["text"] == sample_record["text"]))
    from productbrain.retrieval import _citation

    def citation():
        row = store.source(version)
        revision = evidence.legacy_revision(row)
        return evidence.resolve(evidence.legacy_reference(_citation(row) | {"quote": row["text"]}),
                                {(revision.source_id, version): revision})

    run("legacy_exact_citation", citation, lambda result: require(result.status == "resolved"))
    def projected_citation():
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN")
            return projection.resolve_legacy(db, "", version + "#text")

    run("projected_legacy_citation", projected_citation,
        lambda result: require(result["quote"] == sample_record["text"] and result["version_id"] == version))
    run("legacy_history", store.history, lambda rows: require(len(rows) == batches))
    queries = {
        "graph_page": {"limit": "24"},
        "graph_entity_filter": {"limit": "24", "q": "node-0"},
        "graph_neighborhood": {"limit": "24", "focus": "node-0", "hops": "1"},
    }
    report["payloads"] = {}

    def graph_check(name, result):
        ids = {node["id"] for node in result["nodes"]}
        require(1 <= len(ids) <= 24)
        require(all(e["source_id"] in ids and e["target_id"] in ids for e in result["edges"]))
        if name != "graph_page":
            require("node-0" in ids)
        else:
            require(result["total_nodes"] == manifest["entities"])
            require(result["total_edges"] == manifest["relationships"])
        report["payloads"][name] = {"json_bytes": len(json.dumps(result).encode()), "nodes": len(ids),
                                    "edges": len(result["edges"]), "component_count": len(result["components"])}

    for name, filters in queries.items():
        run(name, lambda: workbench.graph(store, filters), lambda result: graph_check(name, result))

    def check_retrieval(result):
        require(0 < len(result["evidence"]) <= 6)
        for citation in result["evidence"]:
            source = store.source(citation["source_version_id"])
            require(source is not None and source["text"] == citation["quote"])

    for mode in ("keyword", "vector", "temporal_graph"):
        run(mode, lambda: store.query("Finance operators approver eligibility", mode,
                                     as_of="2024-12-31" if mode == "temporal_graph" else None),
            check_retrieval)
    if profile:
        cProfile.runctx("workbench.graph(store, {'limit': '24'})", globals(), locals(), str(profile))

    raw = (HERE.parents[1] / "contracts/examples/proposal-v2-comprehensive.json").read_bytes()
    validation = proposal_v2.validate(raw)
    require(validation["status"] in {"valid", "requires_workspace_verification"})
    ids = sorted(validation["dependencies"])
    session = ReviewSession(path)
    report["proposal"] = {"bytes": len(raw), "items": len(ids)}
    run("v2_validate", lambda: proposal_v2.validate(raw),
        lambda result: require(result == validation))
    run("v2_preview_current", lambda: session.preview(raw, create_product=True),
        lambda result: require(len(result["items"]) == len(ids)))
    preview = session.preview(raw, create_product=True)
    run("v2_apply_only", lambda: session.apply(raw, preview["preview_id"], ids, [], confirmed=True),
        lambda result: require(result["accepted_ids"] == ids), 1, False)

    run("mixed_projection_rebuild", rebuild, lambda value: require(value == "current"), 1, False)
    require(session.receipt(raw, ids, [])["accepted_ids"] == ids)

    with closing(sqlite3.connect(path)) as db:
        require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",))
        require(db.execute("PRAGMA foreign_key_check").fetchone() is None)
        report["projection"] = projection.state(db)["status"]
        report["schema_version"] = db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
        report["counts"] = {}
        for product, label in (("", "legacy_projection"), ("relay", "native")):
            counts = {}
            for table in ("knowledge_identities", "knowledge_revisions"):
                counts[table] = dict(db.execute(
                    f"SELECT category,count(*) FROM {table} WHERE product_id=? GROUP BY category", (product,)))
            for table in ("knowledge_source_versions", "knowledge_passages", "knowledge_revision_evidence"):
                counts[table] = db.execute(f"SELECT count(*) FROM {table} WHERE product_id=?", (product,)).fetchone()[0]
            report["counts"][label] = counts
        report["storage_pages"] = dict(db.execute(
            "SELECT name,sum(pgsize) FROM dbstat GROUP BY name"))
        report["journal_mode"] = db.execute("PRAGMA journal_mode").fetchone()[0]
    report["final_database_bytes"] = path.stat().st_size
    report["idle_sidecars_bytes"] = sum(p.stat().st_size for p in directory.glob("workload.sqlite3-*"))
    run("restore_backup", lambda: migrations.restore(directory / "legacy-backup.sqlite3",
                                                      directory / "restored.sqlite3"), n=1, warm=False)
    report["restored_database_bytes"] = (directory / "restored.sqlite3").stat().st_size
    report["status"] = "complete"
    report.pop("active_operation")


def save(path, report):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--profile", type=Path)
    args = parser.parse_args()
    if args.samples < 1 or args.output.exists() or args.output.suffix != ".json":
        parser.error("Use positive samples and a new .json output path")
    report = {"baseline": BASELINE, "tier": args.tier, "status": "running", "manifest": {}, "operations": {},
              "environment": {"platform": platform.platform(), "python": platform.python_version(),
                              "sqlite": sqlite3.sqlite_version, "temporary_directory": gettempdir(),
                              "cpu": next(line.split(": ", 1)[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
                                          if line.startswith("model name")),
                              "ram": Path("/proc/meminfo").read_text().splitlines()[0]}}
    with TemporaryDirectory(prefix="pb012-") as directory:
        try:
            benchmark(args.tier, args.samples, report, args.output, Path(directory), args.profile)
        except Exception as error:
            report.update(status="failed", error=str(error))
            save(args.output, report)
            raise
    save(args.output, report)


if __name__ == "__main__":
    main()
