"""Measure migration 5 and real reviewed actions on disposable PB-012 fixtures."""

import argparse
import itertools
import json
import statistics
from datetime import datetime
from time import perf_counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from productbrain import entity_lookup, identity_resolution, migrations
from productbrain.identity_review import IdentityReviewSession, associations
from productbrain.review_v2 import ReviewSession
from productbrain.store import Store

from .run import HERE, TIERS, measure
from .workload import generate


def require(condition):
    if not condition:
        raise ValueError("Unexpected identity benchmark result")


def run(path, config):
    records, manifest = generate(config)
    store = Store(path)
    for offset in range(0, len(records), 500):
        batch = records[offset:offset+500]
        require(store.ingest(batch)["imported"] == len(batch))
    del records
    older = {version: sql for version, sql in migrations.MIGRATIONS.items() if version < 5}
    with patch.dict(migrations.MIGRATIONS, older, clear=True):
        migrations.migrate(path, path.with_suffix(".legacy"))
    payload = json.loads((HERE.parents[1] / "contracts/examples/proposal-v2-minimal.json").read_text())
    root = payload["entities"][0]
    # A deep native history and shared evidence exercise bounded preview on
    # top of the much wider legacy compatibility projection.
    representative = root | {"item_id": "other", "entity_id": "other", "name": "Other interview"}
    payload["entities"].append(representative)
    payload["entity_revisions"] = [
        {"item_id":f"test-{index}", "revision_id":f"test-{index}", "entity_type":root["type"],
         "entity":{"kind":"local","id":root["item_id"]}, "evidence":root["evidence"]}
        for index in range(64)
    ]
    raw = json.dumps(payload).encode()
    native = ReviewSession(path)
    context = native.preview(raw, create_product=True)
    initial = native.apply(raw, context["preview_id"], list(context["dependencies"]), [], confirmed=True)
    evidence = initial["evidence_ids"][root["evidence"][0]]
    def pages():
        with closing(migrations._open(path,"ro")) as db:
            return {key:db.execute(f"PRAGMA {key}").fetchone()[0]
                    for key in ("page_count","freelist_count","page_size")}

    output = {"manifest":manifest,"schema4_bytes":path.stat().st_size,"schema4_pages":pages(),"operations":{}}
    output["migration5"] = measure(lambda: migrations.migrate(path,path.with_suffix(".schema4")),1,
                                   lambda result:require(result["applied"]==[5]),warm=False)
    output["schema5_bytes"] = path.stat().st_size
    output["schema5_pages"] = pages()
    with closing(migrations._open(path,"ro")) as db:
        output["empty_action_object_bytes"] = dict(db.execute(
            "SELECT name,sum(pgsize) FROM dbstat WHERE name LIKE '%identity_review_%' GROUP BY name"))
    session = IdentityReviewSession(path)
    counter = itertools.count()
    identity = root["entity_id"]
    last = {}
    write_samples = {"apply":[], "withdrawal":[]}

    def raw_action(kind, key, **fields):
        return json.dumps(dict(version="identity-review/1",operation_id=key,kind=kind,
                               product_id="relay",identity_id=identity,
                               rationale="Synthetic benchmark operation") | fields).encode()

    alias = raw_action("add_alias","alias",label="Benchmark alias",origin="reviewed_assertion")
    preview = session.preview(alias)
    session.apply(alias,preview["preview_id"],confirmed=True)
    simple_alias = raw_action("add_alias","simple-alias",identity_id="other",
                              label="Another alias",origin="reviewed_assertion")
    preview = session.preview(simple_alias)
    session.apply(simple_alias,preview["preview_id"],confirmed=True)

    def preview_only():
        return session.preview(raw_action("reconcile","preview-only",representative_id="other",evidence_id=evidence))

    def pair():
        n = next(counter)
        raw = raw_action("reconcile",f"association-{n}",representative_id="other",evidence_id=evidence)
        approval = session.preview(raw)
        start = perf_counter()
        result = session.apply(raw,approval["preview_id"],confirmed=True)
        write_samples["apply"].append((perf_counter()-start)*1000)
        reverse = raw_action("withdraw_equivalence",f"withdrawal-{n}",reverses=result["operation_id"])
        approval = session.preview(reverse)
        start = perf_counter()
        withdrawal = session.apply(reverse,approval["preview_id"],confirmed=True)
        write_samples["withdrawal"].append((perf_counter()-start)*1000)
        last.update(raw=raw,association=result,withdrawal=withdrawal)
        return withdrawal

    def association_read(cutoff=None):
        with entity_lookup.snapshot(path,"relay") as reader:
            return associations(reader,identity,recorded_cutoff=cutoff)

    def resolve(**fields):
        with entity_lookup.snapshot(path,"relay") as reader:
            return identity_resolution.resolve(reader,**fields)

    cases = (
        ("preview",preview_only,lambda result:require(not result["identities"][0]["impact_complete"])),
        ("preview_apply_and_withdraw_pair",pair,lambda result:require(result["kind"]=="withdraw_equivalence")),
        ("association",association_read,lambda result:require(result["status"]=="complete")),
        ("historical_association",lambda:association_read(datetime.fromisoformat(
            last["association"]["recorded_key"])),
         lambda result:require(any(row["withdrawn_by"] is None for row in result["associations"]))),
        ("receipt",lambda:session.receipt(last["raw"]),lambda result:require(result==last["association"])),
        ("replay",lambda:session.apply(last["raw"],"no-live-preview",confirmed=True),
         lambda result:require(result==last["association"])),
        ("alias",lambda:resolve(label="Another alias"),lambda result:require(result.status=="unique_alias_candidate")),
        ("deep_alias",lambda:resolve(label="Benchmark alias"),lambda result:require(result.status=="incomplete" and len(result.candidates)==1)),
        ("exact",lambda:resolve(identity_id=identity),lambda result:require(result.status=="exact_identity")),
    )
    for name, operation, check in cases:
        output["operations"][name] = measure(operation,20,check)
    for name, samples in write_samples.items():
        measured = samples[1:]
        output["operations"][name] = {"samples_ms":measured,"median_ms":statistics.median(measured),
                                      "p95_ms":sorted(measured)[18]}
    # Repeated timers include the state transitions around each write; receipt
    # size is separately observed without replaying the write lifecycle.
    output["receipt_bytes"] = len(json.dumps(last["association"]).encode())
    output["preview_bytes"] = len(json.dumps(session.preview(raw_action(
        "reconcile","summary",representative_id="other",evidence_id=evidence))).encode())
    with closing(migrations._open(path,"ro")) as db:
        migrations._check_integrity(db)
        output["action_object_bytes"] = dict(db.execute(
            "SELECT name,sum(pgsize) FROM dbstat WHERE name LIKE '%identity_review_%' GROUP BY name"))
        output["action_rows"] = db.execute("SELECT count(*) FROM identity_review_actions").fetchone()[0]
    backup = path.with_suffix(".accepted")
    migrations._copy(path, backup)
    restored = path.with_suffix(".restored")
    output["restoration"] = measure(lambda:migrations.restore(backup,restored),1,
                                    lambda result:require(result["status"]=="ok"),warm=False)
    require(IdentityReviewSession(restored).receipt(last["raw"])==last["association"])
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier",choices=("reference","startup","larger"))
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pb015-bench-") as folder:
        payload = run(Path(folder)/"workspace.sqlite3", TIERS[args.tier])
    with args.output.open("x") as file:
        json.dump(payload,file,indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
