# Internal canonical entity lookup

Use `productbrain.entity_lookup.snapshot(path, product_id)` to open a read-only SQLite transaction over an explicit partition. The transaction pins the migration, projection freshness, product and data reads to one database snapshot. Valid schema histories end at migration 2, 3 or 4. In migration 4, pending terminology keys or a normalization-version mismatch also make the projection stale. A newer snapshot can refuse a stale projection while an already open snapshot continues to see its consistent earlier generation. Queries do not refresh projections or acquire write locks.

```python
from productbrain.entity_lookup import snapshot

with snapshot(path, "relay") as entities:
    identity = entities.identity("delegated-review")
    revision = entities.revision("delegated-review", "delegated-v2")
    history = entities.history("delegated-review", limit=10)
    evidence = entities.evidence("delegated-review", "delegated-v2", limit=10)
```

- `identity` returns the actual stable key. `revision` returns the exact row, including stored type, predecessor, temporal fields, applicability and typed attributes. A missing scalar returns `None`. Revisions retain submitted field deltas and do not synthesize inherited fields. A null label or type is preserved.
- `history` and `evidence` return key-ordered pages of at most 50 rows, with an exclusive cursor for another page. The default size is 20. A missing key produces an empty page. Keep multi-page reads in one short-lived snapshot for consistent results. Cursor order is identifier order and carries no temporal meaning.
- Evidence pointers include immutable source/version and evidence IDs, locator details, and an available stored digest. They exclude quotes and full snapshots. Use existing evidence resolvers to verify content. A pointer does not imply that evidence establishes the claim.
- `current(identity, view)` takes an explicit effective point, recorded cutoff and applicability through `temporal.View`. It applies the existing eligibility and predecessor rules to at most 64 revisions and reports `revision_limit` if more are present. The outcomes are `eligible`, `unknown`, `ineligible`, `ambiguous`, `not_found` and `revision_limit`. Missing precision and mixed day/instant precision yield uncertainty rather than a fabricated conversion. Native rows are accepted review records. Legacy review authority is not inferred by this reader. `accepted_only` therefore excludes legacy rows. Scoped supersession across identities remains separate.
- An explicit empty product key accesses an existing unclassified legacy partition. The canonical historical view requires a classified product. A missing partition, stale projection, incomplete projection and unsupported schema have distinct `LookupUnavailable.code` values. There is no workspace-wide fallback.

This is an internal Python boundary. Operation registry and public exposure belong to PB-023. Existing UI, CLI, API and legacy retrieval retain their published access paths.

## Existing indexes and measurement

Identity and exact revision use complete keys in the published SQLite primary-key indexes. Revision history seeks on the same key prefix with an identifier range. Evidence seeks on its compound association key and joins passage and source-version keys. `EXPLAIN QUERY PLAN` reported indexed `SEARCH` on each table, without a workbench-history scan or temporary sort. Existing legacy graph filtering still scans history, assembles the graph and applies a string filter.

No migration or new index is needed for these queries. Type and normalized-label indexes named in the original task have no matching query in the approved key-based lookup interface. A future candidate query needs an explicit label policy, an authority rule for revision labels, product-scoped ambiguity handling and measured selectivity. PB-014 should establish those requirements and submit a separate additive index proposal if necessary.

Run with the [PB-012 methodology](SCALE_BENCHMARK.md).

```sh
mkdir -p .local/lookup
python -m benchmarks.scale.lookup reference .local/lookup/reference.json
```

Repeat for startup, larger and stress. Stress can reuse an explicitly supplied synthetic PB-012 snapshot via `--disposable-snapshot`. The runner opens it read-only and operates on a temporary copy. Use generated disposable data for all runs.

| Tier | Exact identity p95 | Exact revision p95 | Identity with snapshot open p95 | Prior legacy entity-filter p95 |
| --- | ---: | ---: | ---: | ---: |
| Reference | 0.025 ms | 0.022 ms | 0.477 ms | 4.61 ms |
| Startup | 0.022 ms | 0.029 ms | 0.489 ms | 54.22 ms |
| Larger | 0.020 ms | 0.027 ms | 0.509 ms | 588.47 ms |
| Stress | 0.020 ms | 0.024 ms | 0.496 ms | Deadline exceeded |

These are separate semantics. The legacy operation returns a filtered graph, so the table does not imply a like-for-like speedup. Each indexed case had 20 warmed samples and one separate first-access sample on the same tmpfs-backed host as PB-012. Filesystem caches were uncontrolled. Stress reused the surviving compatibility projection and then applied the same bounded native proposal used for the other tiers. The tested exact lookups met the provisional 25 ms target.

Measured JSON encodings were 14 bytes for the sampled legacy identity, 552 bytes for its exact revision, and 198–201 bytes for one evidence pointer page. Ten history records on the stress entity with 1,597 revisions encoded to 5,610 bytes. Sampled exact-call RSS was approximately 29–43 MiB across cases. Those process totals include the runner and retained allocation from fixture preparation. Individual calls can complete between samples. This does not establish native-v2-at-scale, disk-backed or cold-cache performance.
