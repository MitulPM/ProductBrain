"""Synthetic native scoped relationship budgets. No user workspace input."""
import argparse
from contextlib import closing
from dataclasses import asdict, is_dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import sqlite3
import statistics
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory, gettempdir
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "python"))
from scoped_relations import Endpoint, Relations  # noqa: E402

TIERS = (100, 1000, 10000, 50000)
PRODUCT, COHORT, SEED = "fixture-product", "pilot", "prb090-hub-cycle-v1"
ROOT = Endpoint("f00000", "v1")
NODES = 24
SAMPLES = 100
TIMEOUT_SECONDS = 120


def require(value):
    if not value:
        raise ValueError("Synthetic scale qualification invariant failed.")


def write_report(path, report):
    with NamedTemporaryFile(mode="w", dir=path.parent, prefix=".pb-scale-", delete=False) as output:
        pending = Path(output.name)
        json.dump(report, output, indent=2)
        output.write("\n")
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def elapsed(call):
    begin = time.perf_counter_ns()
    result = call()
    return result, (time.perf_counter_ns() - begin) / 1e6


def stats(values):
    samples = sorted(values)
    return dict(count=len(values), p50_ms=round(statistics.median(values), 4),
                p95_ms=round(samples[math.ceil(.95 * len(samples)) - 1], 4),
                worst_ms=round(samples[-1], 4))


def connection(path, *, readonly=False, factory=sqlite3.Connection):
    value = path.as_uri() + ("?mode=ro" if readonly else "?mode=rw")
    db = sqlite3.connect(value, uri=True, timeout=2.0, factory=factory)
    db.execute("PRAGMA cache_size=-8192")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


class Inspection(sqlite3.Connection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.statements = []

    def execute(self, sql, parameters=()):
        if sql.strip().upper().startswith("SELECT"):
            self.statements.append((sql, parameters))
        return super().execute(sql, parameters)


def corpus(db, size):
    links = Relations(db)
    nodes = [Endpoint(f"f{index:05d}", "v1") for index in range(size)]
    frozen = hashlib.sha256(SEED.encode())
    with db:
        for index, node in enumerate(nodes):
            values = (PRODUCT, node, "all" if index < 70 or index % 9 else "excluded", "time-window")
            links.node(*values)
            frozen.update(repr(values).encode() + b"\n")
        for index, node in enumerate(nodes):
            # 5 edges per entity globally, skewed: a large hub with distinct peers,
            # a two-hop cycle, and low-degree / disconnected portions.
            targets = [nodes[(index + step) % size] for step in range(1, 6)]
            if index == 1:
                targets[0] = ROOT
            for ordinal, target in enumerate(targets):
                src = ROOT if ordinal == 4 and index >= 6 else node
                peer = node if src == ROOT and index >= 6 else target
                row = (PRODUCT, f"e{index:05d}-{ordinal}", src, peer,
                       "DEPENDS_ON", f"fixture-v1-{index:05d}#text")
                links.link(*row)
                frozen.update(repr(row).encode() + b"\n")
            if index and index % 500 == 0:
                db.commit()
    return frozen.hexdigest()


def page(links):
    # Exactly 24 nodes when populated: selected root plus 23 exact distinct peers.
    return links.page(PRODUCT, COHORT, ROOT, limit=NODES - 1)


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      default=lambda part: asdict(part) if is_dataclass(part) else part).encode()


def ids(view):
    return [edge["target"] for edge in view["edges"]]


def assert_page(view):
    require(view["state"] == "page" and view["next"] is not None)
    require(len({ROOT, *ids(view)}) == NODES)


def storage(db):
    dbstat = db.execute("SELECT name,sum(pgsize),count(*) FROM dbstat GROUP BY name ORDER BY name")
    all_pages = {name: dict(bytes=size, pages=count) for name, size, count in dbstat}
    indexes = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='index'")}
    return dict(per_object=all_pages, index_bytes=sum(all_pages[name]["bytes"] for name in indexes),
                page_size=db.execute("PRAGMA page_size").fetchone()[0],
                free_pages=db.execute("PRAGMA freelist_count").fetchone()[0])


def integrity(db):
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    require(not db.execute("PRAGMA foreign_key_check").fetchone())
    # The PRB019 synthetic schema's endpoint policy is in the API, not FK DDL.
    missing = db.execute("""SELECT 1 FROM relation_edges e
        LEFT JOIN relation_nodes a ON (a.product,a.identity,a.revision)=(e.product,e.src,e.src_rev)
        LEFT JOIN relation_nodes b ON (b.product,b.identity,b.revision)=(e.product,e.dst,e.dst_rev)
        WHERE a.identity IS NULL OR b.identity IS NULL LIMIT 1""").fetchone()
    require(not missing)


def copy(source, destination):
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(connection(source, readonly=True)) as origin, closing(connection(destination)) as target:
        origin.backup(target)
        integrity(target)


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def work(size, folder):
    dbpath = folder / "source.sqlite3"
    backup = folder / "backup.sqlite3"
    restore = folder / "restored.sqlite3"
    with closing(sqlite3.connect(dbpath)) as db:
        db.execute("PRAGMA cache_size=-8192")
        corpus_sha, seed_time = elapsed(lambda: corpus(db, size))
    with closing(connection(dbpath, factory=Inspection)) as db:
        links = Relations(db)
        first, first_ms = elapsed(lambda: page(links))
        assert_page(first)
        expected = encoded(first)
        plan = [row[3] for sql, params in db.statements
                for row in sqlite3.Connection.execute(db, "EXPLAIN QUERY PLAN " + sql, params)]
        require(any("relations_out" in row and "SEARCH" in row for row in plan))
        step = 0

        def tick():
            nonlocal step
            step += 1
            return 0

        db.set_progress_handler(tick, 1)
        expect = page(links)
        db.set_progress_handler(None, 0)
        require(encoded(expect) == expected)
        final_values = {}
        for direction, fn in (("page", lambda: page(links)), ("exact", lambda: links.exact(PRODUCT, COHORT, "e00000-0")),
                              ("json", lambda: encoded(first))):
            times = []
            for _ in range(SAMPLES):
                value, ms = elapsed(fn)
                times.append(ms)
                if direction == "page":
                    require(encoded(value) == expected)
                elif direction == "exact":
                    require(value["target"] == Endpoint("f00001", "v1"))
                else:
                    require(value == expected)
                db.statements.clear()
            final_values[direction] = stats(times)
        next_view = links.page(PRODUCT, COHORT, ROOT, after=first["next"], limit=NODES - 1)
        third_view = links.page(PRODUCT, COHORT, ROOT, after=next_view["next"], limit=NODES - 1)
        unique = set(ids(first)) | set(ids(next_view)) | set(ids(third_view))
        require(len(unique) == 3 * (NODES - 1) and next_view["next"] is not None)
        trace = links.trace(PRODUCT, COHORT, ROOT, width=8, depth=2)
        require(trace["revisited"] and trace["truncated"])
        require(len({p["node"] for p in trace["paths"]}) == len(trace["paths"]))
        require(links.page(PRODUCT, COHORT, ROOT, enabled=False) ==
                {"state": "expansion_off", "edges": [], "next": None, "snapshot": None})
        # The same exact independently indexed row remains readable without graph expansion.
        require(links.exact(PRODUCT, COHORT, "e00000-0") is not None)
        counts = [db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                  for table in ("relation_nodes", "relation_edges")]
        require(counts == [size, 5 * size])
        spaces = storage(db)
    source_digest = digest(dbpath)
    _, backup_ms = elapsed(lambda: copy(dbpath, backup))
    old_backup = digest(backup)
    _, restore_ms = elapsed(lambda: copy(backup, restore))
    require(digest(dbpath) == source_digest and digest(backup) == old_backup)
    with closing(connection(restore)) as db:
        require(encoded(page(Relations(db))) == expected)
    reopens = []
    for _ in range(SAMPLES):
        def reopen():
            with closing(connection(dbpath)) as db:
                return page(Relations(db))
        value, ms = elapsed(reopen)
        require(encoded(value) == expected)
        reopens.append(ms)
    final_values["warm_connection_open_and_page"] = stats(reopens)
    return dict(status="complete", format="native scoped relation fixture only", tier=size,
                corpus_sha256=corpus_sha, node_count=counts[0], edge_count=counts[1],
                seed_ms=seed_time, first_connection_lookup_ms=first_ms, filesystem_cache="uncontrolled",
                page_nodes=NODES, first_page_json_bytes=len(expected), measured=final_values,
                all_sqlite_vm_instructions_for_page=step, plan=plan, storage=spaces,
                files=dict(source=dbpath.stat().st_size, backup=backup.stat().st_size,
                           restored=restore.stat().st_size), peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                backup_and_validate_ms=backup_ms, restore_and_validate_ms=restore_ms,
                cycles_and_truncated_list=True, parity_exact_and_bounded_disabled=True,
                p95_gate_10k=(final_values["page"]["p95_ms"] <= 300 and len(expected) < 256 * 1024)
                if size == 10000 else None)


def host():
    cpuinfo = Path("/proc/cpuinfo").read_text().splitlines()
    memory = Path("/proc/meminfo").read_text().splitlines()[0]
    fs = Path("/proc/self/mountinfo").read_text().splitlines()
    temporary = Path(gettempdir()).resolve()
    mounts = [(len(Path(entry.split()[4]).parts), entry.split(" - ")[1].split()[0])
              for entry in fs if temporary.is_relative_to(Path(entry.split()[4]))]
    return dict(platform=platform.machine(), kernel=platform.release(), python=sys.version.split()[0],
                sqlite=sqlite3.sqlite_version, host_memory=memory,
                cpu=next((r.split(":", 1)[1].strip() for r in cpuinfo if r.startswith("model name")), "unreported"),
                temporary_filesystem=max(mounts, default=(0, "unreported"))[1],
                power="not measured", filesystem_cache="not flushed or controlled")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("report", type=Path, help="New developer evidence report file; no user workspace path")
    p.add_argument("--tier-timeout-seconds", type=float, default=TIMEOUT_SECONDS,
                   help="Cap each complete tier; use a short value to exercise incomplete outputs")
    args = p.parse_args()
    if not 0 < args.tier_timeout_seconds <= TIMEOUT_SECONDS:
        p.error("Tier timeout must be greater than zero and no more than 120 seconds.")
    if args.report.suffix != ".json" or args.report.exists():
        p.error("Use a new .json report path.")
    report = dict(environment=host(), tier_timeout_seconds=args.tier_timeout_seconds, native=[], legacy=dict(status="not rerun; see pinned source benchmark"))
    with args.report.open("x") as initial:
        json.dump(report, initial, indent=2)
    for size in TIERS:
        entry = dict(tier=size, status="incomplete", reason="started, awaiting bounded outcome")
        report["native"].append(entry)
        write_report(args.report, report)
        try:
            with TemporaryDirectory(prefix="pb-scale-fixture-") as scratch:
                output = subprocess.check_output(
                    [sys.executable, str(Path(__file__).resolve()), "--native-fixture", str(size)],
                    cwd=scratch, timeout=args.tier_timeout_seconds, text=True)
            result = json.loads(output)
            require(result["tier"] == size and result["status"] == "complete")
            entry.update(result)
            entry.pop("reason", None)
        except subprocess.TimeoutExpired:
            entry["reason"] = "tier deadline exceeded; no partial series used"
        except (subprocess.CalledProcessError, ValueError):
            entry["reason"] = "qualification operation failed; no partial series used"
        write_report(args.report, report)
    if any(item["status"] != "complete" or item.get("p95_gate_10k") is False for item in report["native"]):
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--native-fixture":
        size = int(sys.argv[2])
        require(size in TIERS)
        folder = Path.cwd()
        require(folder.name.startswith("pb-scale-fixture-") and not folder.stat().st_mode & 0o077)
        require(not any(folder.iterdir()))
        print(json.dumps(work(size, folder)))
    else:
        main()
