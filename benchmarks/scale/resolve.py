"""Migration-4 storage and end-to-end resolution on PB-012 fixtures."""

import argparse
import json
import platform
import sqlite3
from contextlib import closing
from dataclasses import asdict, is_dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from productbrain import entity_lookup, identity_resolution, label_storage, migrations, projection, review_storage
from productbrain.review_v2 import ReviewSession
from productbrain.store import Store
from productbrain.temporal import View

from .run import HERE, TIERS, measure
from .workload import generate


def checked(value):
    if not value:
        raise ValueError("Unexpected benchmark result")


def stage3(path, directory, tier, existing):
    original = json.loads((HERE / "manifests.json").read_text())[tier]
    if existing:
        with closing(migrations._open(existing, "ro")) as source, closing(sqlite3.connect(path)) as target:
            checked(source.execute("SELECT count(*) FROM versions").fetchone()[0] == original["source_versions"])
            checked(source.execute("SELECT max(version) FROM schema_migrations").fetchone() == (3,))
            source.backup(target)
    else:
        records, manifest = generate(TIERS[tier])
        checked(manifest == original)
        store = Store(path)
        for offset in range(0, len(records), 500):
            batch = records[offset:offset + 500]
            checked(store.ingest(batch)["imported"] == len(batch))
        with patch.dict(migrations.MIGRATIONS, {k: v for k, v in migrations.MIGRATIONS.items() if k < 4}, clear=True):
            migrations.migrate(path, directory / "pre-v3.sqlite3")
    return original


def refresh(path):
    with closing(migrations._open(path, "rw")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE knowledge_projection SET generation=generation+1")
        review_storage.refresh(db)
        return projection.state(db)["status"] == "current"


def run(directory, tier, existing):
    path = directory / "synthetic.sqlite3"
    manifest = stage3(path, directory, tier, existing)
    raw_example = (HERE.parents[1] / "contracts/examples/proposal-v2-comprehensive.json").read_text()
    session = ReviewSession(path)

    def native_apply(product):
        payload = json.loads(raw_example)
        payload.update(product_id=product, proposal_id=f"bench-{product}")
        for row in payload["entity_revisions"]:
            if row["revision_id"] in ("delegated-v1", "delegated-v2", "manual-v1"):
                row["name"] = "Prior approval" if row["revision_id"] == "delegated-v1" else "Approval rules"
                row["applicability"] = {"state": "universal"}
        raw = json.dumps(payload).encode()
        preview = session.preview(raw, create_product=True)
        return measure(
            lambda: session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True),
            1, lambda receipt: checked(receipt["status"] == "ok"), warm=False)

    schema3_apply = native_apply("before")
    report = {"tier": tier, "manifest": manifest, "platform": platform.platform(), "sqlite": sqlite3.sqlite_version,
              "legacy_schema3_file_bytes": path.stat().st_size}
    with closing(migrations._open(path, "ro")) as db:
        report["schema3_page_count"] = db.execute("PRAGMA page_count").fetchone()[0]
        report["page_size"] = db.execute("PRAGMA page_size").fetchone()[0]
    report["schema3_stale_refresh"] = measure(lambda: refresh(path), 1, checked, warm=False)
    sync = label_storage.sync

    def measured_sync(*args, **kwargs):
        start = perf_counter()
        result = sync(*args, **kwargs)
        report["migration4_backfill_ms"] = (perf_counter() - start) * 1000
        return result

    with patch.object(label_storage, "sync", side_effect=measured_sync):
        report["migration4"] = measure(lambda: migrations.migrate(path, directory / "pre-v4.sqlite3"), 1,
                                      lambda result: checked(result["applied"] == [4]), warm=False)
    report["native_apply_schema3"] = schema3_apply
    report["schema4_stale_refresh"] = measure(lambda: refresh(path), 1, checked, warm=False)
    report["schema4_file_bytes"] = path.stat().st_size
    with closing(migrations._open(path, "ro")) as db:
        report["schema4_page_count"] = db.execute("PRAGMA page_count").fetchone()[0]
        report["storage_bytes"] = dict(db.execute(
            "SELECT name,sum(pgsize) FROM dbstat WHERE name LIKE 'entity_%' GROUP BY name"))
        report["plans"] = {
            name: [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql,
                                                ("", "approval policy", identity_resolution._cutoff(None), 65))]
            for name, sql in (("label", identity_resolution.LABEL_SQL), ("alias", identity_resolution.ALIAS_SQL))
        }

    def rebuild():
        with closing(migrations._open(path, "rw")) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            label_storage.sync(db, rebuild=True)
            return label_storage.ready(db)
    report["schema4_full_key_rebuild"] = measure(rebuild, 1, checked, warm=False)

    for product in ("relay", "separate"):
        report[f"native_apply_{product}"] = native_apply(product)

    with closing(migrations._open(path, "rw")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        for product, alias, identity, label in (
            ("relay", "a", "manual-review", "AR"), ("relay", "b", "delegated-review", "AR"),
            ("relay", "c", "delegated-review", "Quick approval"), ("separate", "a", "manual-review", "AR"),
        ):
            db.execute("""INSERT INTO entity_alias_assertions
                (product_id,alias_id,identity_id,label,origin,reviewed_action_id,recorded_at)
                VALUES (?,?,?,?,'reviewed_assertion','test-bench','2026-01-01T00:00:00+00:00')""",
                (product, alias, identity, label))
        label_storage.sync(db)

    def lookup(product, **kwargs):
        with entity_lookup.snapshot(path, product) as reader:
            return identity_resolution.resolve(reader, **kwargs)

    operations = (
        ("identity", "", {"identity_id": "node-0"}, {"exact_identity"}),
        ("common", "", {"label": "approval policy"}, {"incomplete", "multiple_candidates", "unique_label_candidate"}),
        ("absent", "", {"label": "absent term"}, {"no_candidate"}),
        ("type", "relay", {"label": "Approval rules", "entity_type": "decision"}, {"multiple_candidates"}),
        ("type_common", "", {"label": "approval policy", "entity_type": "feature"}, {"incomplete", "no_candidate"}),
        ("alias", "relay", {"label": "Quick approval"}, {"unique_alias_candidate"}),
        ("ambiguous_alias", "relay", {"label": "AR"}, {"multiple_candidates"}),
        ("cross_partition_alias", "separate", {"label": "AR"}, {"unique_alias_candidate"}),
        ("history", "relay", {"label": "Prior approval", "view": View(
            "relay", date(2024, 12, 1), date.max, {"state": "universal"})}, {"unique_label_candidate"}),
        ("early", "relay", {"label": "Approval rules", "recorded_cutoff": date(1900, 1, 1)}, {"no_candidate"}),
    )
    report["operations"] = {}
    for name, product, query, expected in operations:
        operation = lambda: lookup(product, **query)
        result = measure(operation, 20, lambda value: checked(value.status in expected))
        value = operation()
        result.update(status=value.status, limits=value.limits, count=len(value.candidates), encoded_bytes=len(
            json.dumps(value, default=lambda item: asdict(item) if is_dataclass(item) else str(item)).encode()))
        report["operations"][name] = result
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--disposable-snapshot", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pb014-integrated-") as work:
        result = run(Path(work), args.tier, args.disposable_snapshot)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
