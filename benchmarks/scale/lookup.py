"""PB-013 lookup measurements on PB-012 synthetic inputs and schema 3."""

import argparse
import json
import platform
import sqlite3
from contextlib import closing
from dataclasses import asdict, is_dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from productbrain import entity_lookup as lookup, migrations, review_v2
from productbrain.store import Store
from .run import HERE, TIERS, measure
from .workload import generate


def encode(value):
    return json.dumps(value, default=lambda item: asdict(item) if is_dataclass(item) else str(item)).encode()


def benchmark(tier, existing):
    original = json.loads((HERE / "manifests.json").read_text())[tier]
    with TemporaryDirectory(prefix="pb013-") as directory:
        path = Path(directory) / "synthetic.sqlite3"
        if existing:
            # Only an explicitly supplied disposable PB-012 database is accepted.
            # Check identity/source dimensions before operating on a copied snapshot.
            original_path = Path(existing).resolve()
            with closing(migrations._open(original_path, "ro")) as db:
                count = db.execute("SELECT count(*) FROM versions WHERE source_id GLOB 'identity-*' "
                                   "OR source_id GLOB 'relationships-*'").fetchone()[0]
                if count != original["source_versions"]:
                    raise ValueError("Database does not match the selected synthetic tier")
                with closing(sqlite3.connect(path)) as copy:
                    db.backup(copy)
        else:
            records, manifest = generate(TIERS[tier])
            assert manifest == original
            store = Store(path)
            for offset in range(0, len(records), 500):
                batch = records[offset:offset + 500]
                assert store.ingest(batch)["imported"] == len(batch)
            del records
            migrations.migrate(path, Path(directory) / "before.sqlite3")

        with lookup.snapshot(path, "") as reader:
            identity = "node-0"
            revision = reader.history(identity, limit=1).records[0].revision_id
            most_revised = max((f"node-{i}" for i in (0, 1, original["entities"] // 4)),
                               key=lambda key: len(reader.history(key, limit=50).records))
            plans = query_plans(path, identity, revision)
            operations = {}
            cases = (
                ("identity", lambda r: r.identity(identity), lambda x: x == ("", identity)),
                ("revision", lambda r: r.revision(identity, revision), lambda x: x.revision_id == revision),
                ("missing", lambda r: r.identity("lookup-absent"), lambda x: x is None),
                ("history", lambda r: r.history(identity, limit=10), lambda x: 0 < len(x.records) <= 10),
                ("history_revised", lambda r: r.history(most_revised, limit=10), lambda x: 0 < len(x.records) <= 10),
                ("evidence", lambda r: r.evidence(identity, revision, limit=10),
                 lambda x: len(x.records) == 1 and x.records[0].version_id == revision),
            )
            for label, operation, correct in cases:
                operations[label] = timed(lambda: operation(reader), correct)
        def open_and_find():
            with lookup.snapshot(path, "") as reader:
                return reader.identity(identity)
        operations["identity_with_snapshot_open"] = timed(open_and_find, lambda x: x == ("", identity))
        session = review_v2.ReviewSession(path)
        raw = (HERE.parents[1] / "contracts/examples/proposal-v2-comprehensive.json").read_bytes()
        preview = session.preview(raw, create_product=True)
        session.apply(raw, preview["preview_id"], sorted(preview["dependencies"]), [], confirmed=True)
        with lookup.snapshot(path, "relay") as reader:
            operations["cross_product_rejection"] = timed(lambda: reader.identity(identity), lambda x: x is None)
            operations["native_identity"] = timed(lambda: reader.identity("delegated-review"),
                                                  lambda x: x is not None)
            operations["native_revision"] = timed(lambda: reader.revision("delegated-review", "delegated-v2"),
                                                  lambda x: x is not None)
        with closing(migrations._open(path, "ro")) as db:
            count = db.execute("SELECT count(*) FROM knowledge_revisions "
                               "WHERE product_id='' AND category='entity' AND identity_id=?",
                               (most_revised,)).fetchone()[0]
        return {"tier": tier, "manifest": original, "plans": plans, "operations": operations,
                "revised_identity": most_revised, "revised_identity_revision_count": count,
                "copied_pb012_snapshot": bool(existing), "python": platform.python_version(),
                "platform": platform.platform(), "sqlite": sqlite3.sqlite_version}


def timed(operation, correct):
    def check(result):
        if not correct(result):
            raise ValueError("Unexpected lookup result")
    measurements = measure(operation, 20, check)
    measurements["result_json_bytes"] = len(encode(operation()))
    return measurements


def query_plans(path, identity, revision):
    cases = (
        ("identity", lookup.IDENTITY_SQL, ("", identity)),
        ("revision", lookup.REVISION_SQL, ("", identity, revision)),
        ("history", lookup.HISTORY_SQL, ("", identity, "", 11)),
        ("evidence", lookup.EVIDENCE_SQL, ("", identity, revision, "", 11)),
    )
    with closing(migrations._open(path, "ro")) as db:
        plans = {name: [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, args)]
                 for name, sql, args in cases}
    if any(any("SCAN" in row or "TEMP B-TREE" in row for row in lines) for lines in plans.values()):
        raise ValueError(f"Lookup plan lost its keyed access: {plans}")
    return plans


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--disposable-snapshot", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output file")
    result = benchmark(args.tier, args.disposable_snapshot)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
