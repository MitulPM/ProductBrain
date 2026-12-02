# Local scale benchmark

PB-012 pins the published v0.0.2 runtime at `605df55b43b7c52028cabe263fe224f84feb0c26`. This is a development benchmark. The application, schemas, indexes, retrieval behavior and user interfaces retain their published behavior.

| Tier | Entity identities | Directed relationship identities | Role |
| --- | ---: | ---: | --- |
| Reference | 100 | 500 | Fast diagnostic and reproducible reference |
| Startup | 1,000 | 5,000 | Initial substantial collection |
| Larger | 10,000 | 50,000 | Multi-year collection |
| Stress | 50,000 | 250,000 | Skewed degrees, long dependency chains and greater revision/content density |

Frozen Relay is the semantic reference. The generated workloads borrow Relay topics such as approval, connector policy and delegation. Separate area communities, prerequisite chains, a disconnected group, isolates, duplicated labels, longer labels, missing dates, revisions and shared passages exercise the legacy path. Generated relation endpoints are checked against the canonical predicate registry. Type intent is in the manifest. Ordinary legacy import leaves entity types and product association unclassified, as in production.

A bounded comprehensive Relay-derived v2 proposal separately exercises native typed knowledge, restricted scope, source revisions, exact line evidence, decisions, lineage and claims through existing validation and the workspace-aware preview and apply service. The harness supplies an explicit synthetic confirmation and times the service call. Terminal input and human decision time are outside that measurement. Full native scale, alias lookup, indexed entity search, typed traversal and scoped native retrieval are unmeasured or unavailable through the existing runtime. No v2 writes bypass the existing apply service.

## Run locally

Run on Linux from a source checkout. The utility uses the standard library and SQLite `dbstat` for storage breakdown. Set `TMPDIR` to an isolated location with enough capacity. The scripts create and normally remove disposable databases. An externally interrupted run can leave a temporary directory. For reliable comparisons, record the mount backing `TMPDIR` and run tiers serially on an otherwise idle machine.

```sh
mkdir -p .local/scale
for tier in reference startup larger stress; do
  timeout 240 python -m benchmarks.scale.run "$tier" ".local/scale/$tier.json" \
    --profile ".local/scale/$tier.prof"
  printf '%s exit status %s\n' "$tier" "$?"
done
python -m unittest discover -s benchmarks/scale -v
```

Each report contains the exact configuration, generator version, input digest, actual record counts, host information, correctness checks, query plans, raw latency and RSS observations, storage breakdown and operation status. Preserve failed reports. An exit code of 124 with a report still marked running means the external deadline interrupted the active operation shown there. Development outputs belong in ignored paths. The repository retains a small reference report.

### Measurement protocol

- Warm-up records first access separately, discards its result, then takes 20 serial samples. Filesystem cache is uncontrolled. No cold-cache claim. Use nearest-rank p95 only from at least 20 samples. Initial setup, ingestion, migration, stale projection refresh, native apply and restore are single observations on each tier.
- `perf_counter` times backend calls through completion. Payload encoding, independent result checks and profiling are outside the timing window. RSS and SQLite journal/WAL/SHM sizes are sampled every 5 ms, plus RSS start and end. Fast operations can complete between samples. RSS includes the Python allocator and client-side returned objects. End RSS across iterations is a retention indicator, with no leak verdict.
- Legacy ingestion uses supported `Store.ingest` batches of up to 500 validated sources. Rows and fingerprints use actual persisted versions. The migration timing combines exclusive backup, full projection backfill and integrity checks. The runner's `projection_rebuild` and `mixed_projection_rebuild` keys time stale-state refresh and validation of an already populated projection. They exercise the scan path, including preservation of a native receipt in the mixed case. They do not time full reprojection.
- Graph requests use a 24-node page. Component memberships can still carry IDs outside the page. Output checks verify identities, edge counts, displayed endpoints and exact retrieval quotes. Legacy retrieval selects up to six evidence records. The benchmark measures the synthetic question, including keyword/vector and temporal graph modes. The vector case is the existing deterministic local concept mode.
- Database totals and `dbstat` page sizes are physical file observations. The total includes repeated legacy content, indexes, projected revisions and shared passage associations. Ratios are workload-specific. The restore measurement uses the pre-migration backup. A restore should create a distinct destination.

## Provisional backend budgets

Treat the budgets as testable goals for representative bounded queries. Compare each operation only when result scope and payload limits are equivalent. The source/citation budget allows time for opening the workspace and validating exact evidence. Neighborhood and traversal allowances grow with the amount of graph work. Context assembly has a larger allowance because it can verify multiple sources and produce more output.

| Operation | Target p95 | Reference comparison |
| --- | ---: | --- |
| Indexed exact entity lookup | 25 ms | Legacy graph string filter is a scan proxy |
| Exact source and citation | 100 ms | Measured directly and through legacy projection |
| Bounded entity search | 250 ms | Canonical operation pending |
| One-hop neighborhood | 200 ms | Legacy one-hop request, including whole-graph assembly |
| Bounded multi-hop traversal | 500 ms | Typed canonical operation pending |
| Graph page | 300 ms | Legacy page includes full component memberships |
| Scoped temporal retrieval | 750 ms | Legacy temporal graph is a proxy |
| Evidence-context assembly | 1,500 ms | Full workflow budget pending matched context experiments |

Track bytes, RSS, and recovery headroom per tier before setting hard storage budgets. Reserve space for the workspace, backup and sampled journal concurrently, with additional space for the restore destination if needed. Report ratios and absolute peaks, and rerun under disk-backed and lower-memory conditions before publishing capacity guidance.

| Resource | Startup planning allowance | Larger planning allowance |
| --- | ---: | ---: |
| Backend process RSS for the tested operation mix | 128 MiB | 256 MiB |
| Disposable local workspace, backups, and restore copies | 64 MiB | 512 MiB |

These allowances give headroom over this workload's measured usage. They apply to the synthetic configuration and journal mode above. Native-scale data, larger snapshots, concurrent readers, model loading, and disk-backed recovery need separate measurements.

## Reference findings

The published exact source lookup uses the SQLite version primary-key index. Across the first three tiers, source and exact citation operations stayed below 1 ms p95 on the measured host. This supports keeping the current SQLite store while changing the shape of later entity, traversal and search queries.

At 10,000 entities, the existing one-hop graph, graph page and temporal graph proxies recorded about 667 ms, 692 ms and 762 ms p95. A separate profiled graph-page call took 0.98 seconds, including about 0.16 seconds in history loading and 0.20 seconds encoding edge IDs. It visited all 50,000 edges before emitting a 24-node page. The history plan showed a versions scan and a temporary sort. The page also serialized to about 272 KiB when encoded separately. The scan, materialization and response shape merit separate treatment. This evidence does not isolate a SQLite engine limitation.

At that tier, the legacy file was about 15 MiB and the migrated file about 192 MiB. The same workload held 7,251 source versions, 111,004 projected entity revisions and 50,000 relationship revisions. Source-version and passage counts do not equate to the number of links that reference the passages. Make future comparisons by dimension.

| Follow-on | Measurement to preserve |
| --- | --- |
| PB-013 | Compare exact present, missing and duplicate-label lookups against the legacy filter proxy. Verify product partition and query plans. |
| PB-014–015 | Include alternate terminology and same-label independent identities. Measure ambiguous-result limits and reconcile only with reviewed provenance. |
| PB-016 | Separate no-op stale-state refresh, one changed source, and full migration. Measure repeated source updates and dependent refresh work. |
| PB-017–018 | Compare the same hub and sparse seed with explicit hop/result cuts. Measure component payload bytes separately from page size. |
| PB-019–020 | Compare bounded search and ranking against keyword and concept proxies across the same workload and relevance set. Preserve exact citation checks and isolate offline model costs. |
| PB-021 | Repeat on disk with controlled cache conditions, comparable RSS and time limits. Track per-table page deltas and backup headroom. |

Release maintenance item. GitHub CI reported that older workflow actions targeted the deprecated Node.js 20 runner runtime. Handle action upgrades separately.

For these three tiers, migrated storage was about 20–21 kB per logical entity, 1.2–1.4 kB per projected entity-or-relationship revision, and 28 kB per unique legacy passage. The total database size is the numerator each time. These are normalization ratios, not marginal row costs. At the larger tier, legacy source text accounted for 3.26 MB before payload metadata and duplication, and explicit and automatic indexes accounted for roughly 65 MB of the final SQLite file.

The 50,000-entity stress run completed legacy ingest, migration, stale refresh, exact lookups, full history and a 20-sample graph-page series. The graph page reached **4.68 s p95**, returned about **10.5 MiB** when serialized and used about **481 MiB** peak sampled process RSS. Migration took about **100 s** and the SQLite file reached about **1.00 GiB**. The overall 240-second run then timed out during the entity filter series. Later operations have no stress-tier timing in this run.
