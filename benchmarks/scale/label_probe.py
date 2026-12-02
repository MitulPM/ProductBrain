"""Measure candidate-key alternatives on a disposable sidecar. No runtime migration."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from productbrain.identity_labels import NORMALIZATION_VERSION, comparison_key
from productbrain.migrations import _open, migrate
from productbrain.store import Store

from .run import TIERS, measure
from .workload import generate

CAP = 128
BASE = """
SELECT identity_id, revision_id FROM knowledge_revisions
WHERE product_id=? AND category='entity'
  AND label_key(json_extract(metadata, '$.name'))=? LIMIT ?
"""
CANDIDATES = """
SELECT identity_id, revision_id, label, entity_type, recorded_at
FROM label_probe
WHERE product_id=? AND label_key=? AND recorded_at<=?
ORDER BY recorded_at, identity_id, revision_id LIMIT ?
"""
TYPED = CANDIDATES.replace("AND recorded_at<=?", "AND entity_type=? AND recorded_at<=?")
CUTOFF = "9999-12-31T23:59:59.999999+00:00"


def safe_key(value):
    try:
        return comparison_key(value)
    except ValueError:
        return None


def sample(db, sql, args, repetitions=20):
    def operation():
        return db.execute(sql, args).fetchall()

    def check(rows):
        if len(rows) > CAP + 1:
            raise ValueError("Candidate row budget exceeded")

    result = measure(operation, repetitions, check)
    rows = operation()
    result.update(rows=len(rows), encoded_bytes=len(json.dumps(rows).encode()),
                  plan=[row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, args)])
    return result


def write_probe(db):
    def write():
        db.execute("SAVEPOINT probe_write")
        try:
            return db.execute("INSERT INTO label_probe VALUES (?,?,?,?,?,?,?)",
                              ("", "probe-write", "probe-write", "Sample", "sample", None, CUTOFF)).rowcount
        finally:
            db.execute("ROLLBACK TO probe_write")
            db.execute("RELEASE probe_write")

    def check(count):
        if count != 1:
            raise ValueError("Unexpected row count in write probe")

    return measure(write, 20, check)


def probe(source, sidecar):
    source.create_function("label_key", 1, safe_key, deterministic=True)
    with closing(sqlite3.connect(sidecar)) as target, target:
        target.execute("""
            CREATE TABLE label_probe (
                product_id TEXT NOT NULL, identity_id TEXT NOT NULL, revision_id TEXT NOT NULL,
                label TEXT NOT NULL, label_key TEXT NOT NULL, entity_type TEXT,
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (product_id, identity_id, revision_id)
            ) WITHOUT ROWID
        """)
        start = perf_counter()
        source_rows = source.execute("""
            SELECT product_id,identity_id,revision_id,json_extract(metadata,'$.name'),
                   entity_type,recorded_at FROM knowledge_revisions WHERE category='entity'
        """)
        def label_rows():
            for product, identity, revision, label, kind, recorded in source_rows:
                key = safe_key(label)
                if key:
                    yield product, identity, revision, label, key, kind, recorded
        target.executemany("INSERT INTO label_probe VALUES (?,?,?,?,?,?,?)", label_rows())
        target.commit()
        rows = target.execute("SELECT count(*) FROM label_probe").fetchone()[0]
        build_ms = (perf_counter() - start) * 1000
        baseline = sample(source, BASE, ("", "no-such-label", CAP + 1), 3)
        before = sidecar.stat().st_size
        row_only_write = write_probe(target)
        start = perf_counter()
        target.execute("CREATE INDEX by_label ON label_probe(product_id,label_key,recorded_at,identity_id,revision_id)")
        target.commit()
        create_key_ms = (perf_counter() - start) * 1000
        after = sidecar.stat().st_size
        key_write = write_probe(target)
        common = "approval policy"
        ops = {
            "common": sample(target, CANDIDATES, ("", common, CUTOFF, CAP + 1)),
            "missing": sample(target, CANDIDATES, ("", "no-such-label", CUTOFF, CAP + 1)),
            "recorded_before_data": sample(target, CANDIDATES, ("", common, "1900-01-01", CAP + 1)),
            "type_during_sql_probe": sample(target, TYPED, ("", common, "feature", CUTOFF, CAP + 1)),
        }
        start = perf_counter()
        target.execute("CREATE INDEX by_label_type ON label_probe(product_id,label_key,entity_type,recorded_at,identity_id,revision_id)")
        target.commit()
        create_type_ms = (perf_counter() - start) * 1000
        ops["type_with_second_index"] = sample(target, TYPED, ("", common, "feature", CUTOFF, CAP + 1))
        return {
            "normalization_version": NORMALIZATION_VERSION, "rows": rows,
            "baseline_absent": baseline, "operations": ops,
            "rolled_back_write": {"row_only": row_only_write, "with_key": key_write},
            "build_ms": build_ms, "create_key_index_ms": create_key_ms,
            "create_type_index_ms": create_type_ms, "row_storage_bytes": before,
            "key_index_growth_bytes": after - before,
            "type_index_growth_bytes": sidecar.stat().st_size - after,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--disposable-snapshot", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pb014-probe-") as root:
        root = Path(root)
        path = args.disposable_snapshot
        if path is None:
            path = root / "canonical.sqlite3"
            store = Store(path)
            records, manifest = generate(TIERS[args.tier])
            assert manifest["source_versions"] == len(records)
            for offset in range(0, len(records), 500):
                batch = records[offset:offset + 500]
                assert store.ingest(batch)["imported"] == len(batch)
            del records
            migrate(path, root / "before.sqlite3")
        with closing(_open(path, "ro")) as source:
            result = probe(source, root / "probe.sqlite3")
    with args.output.open("x") as output:
        json.dump({"tier": args.tier, "sqlite": sqlite3.sqlite_version, **result}, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
