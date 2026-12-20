# PRB-090 · Relationship scale and storage qualification

**Status: synthetic Python/SQLite qualification.** Not an installed, production or user benchmark.
The pinned predecessor tree is `bd5ddbd`. PRB-019's `scoped_relations.Relations` owns
exact revision, scoped indexed keyset paging and the bounded trace. The PRB-050 packaged
fixture calls the higher-level `dependency_impact.trace` and exact evidence resolution
on a smaller seeded case. The scale runner exercises the real PRB-019 page/read seam in
the actual SQLite relation schema, not the full decision/evidence store. This tree does not
expose these measurements through a live owner catalog or a modern migration route.
PRB-085/089 and installed graph qualification are independent gates.

PB-012/PB-021 provide the historical workload methodology and baselines. PB-022's release
qualification is not assumed. DL-095's full restart/comparison/retrieval/export journey is
not exercised by a backend graph benchmark. At this pin existing Relations and packaged
replay source checks passed (2 and 1 tests respectively) before the runner was added.

## Reproduce

Run on Linux with Python 3.12+ and SQLite built with `dbstat`. Use a new report filename.
Set `TMPDIR` to a private, disposable directory to select the backing filesystem.

```sh
python -m unittest discover -s tests -p test_scoped_relations.py
python -m unittest discover -s tests -p test_dependency_graph_replay.py
TMPDIR=/private/disposable python scripts/qualify_relationship_scale.py /tmp/new-scale-report.json
TMPDIR=/private/disposable python scripts/qualify_relationship_scale.py /tmp/new-timeout-report.json --tier-timeout-seconds .001
```

The forced timeout exits nonzero, marks all four tiers incomplete, publishes no partial
timings and removes the bounded runner-created temporary directories. Each usual tier gets a
120-second deadline. An interrupted external run's report remains incomplete for the active tier.
No existing database or user path is accepted. A no-op code revert removes the experiment.

## Measurement protocol

Each tier uses 100/1,000/10,000/50,000 unique exact identity/revision pairs and
500/5,000/50,000/250,000 directed edges, respectively. The fixed high-degree hub has a cycle,
exclusions, and a fixed horizontal page: one selected root plus 23 authorized distinct peers.
Two expansions, consistent cursor snapshot, unique results, a visible trace frontier, and a
read-only exact fallback are checked. Case-specific exact evidence and browser focus are not
measured here. Synthetic IDs and the graph input fingerprint are deterministic. The runner
performs 100 warm observations per path and times SQL/API, JSON and warm connection reopen
separately; exact-row lookup is **not** a graph-page improvement comparator. Reports record
p50, nearest-rank p95, worst, disposable database plus backup plus restore bytes, on-disk table
and per-index bytes, and Linux per-tier process high-water RSS (includes setup/runtime; not a
page-only RSS estimate). SQL plans and instruction count run separately from timings.
Backup/restore each include integrity and endpoint checks and revalidate identical bounded
output. Relation tables don't declare endpoint foreign keys; explicit anti-joins check endpoints.

First connection access follows corpus creation and is separately reported. **No cold filesystem
or modest-device qualification.** Disk cache was not evicted or controlled, power was not
controlled, and no memory constraint was applied. CPU/Linux/Python/SQLite class and backing
filesystem are recorded by the runner.

## Observed native format • ext4

Linux x86-64 6.18.64, Xeon Platinum 8573C class runner, approximately 10 GiB reported
host memory, Python 3.12.16, SQLite 3.55.0. All four tiers completed with 100 warm samples
per measured path. Every tested page is 5,727 bytes, uses 656 SQLite VM instructions and
uses the bounded `relations_out` search, `relations_snapshot` covering index and exact
endpoint indexes. The 10k page passes the **backend-only** provisional 300 ms p95 and
256 KiB payload budgets. All file copies were checked independently and the original
bytes matched after backup and restore.

| Identities / edges | Page p50 / p95 / worst (ms) | Exact p95 (ms) | JSON p95 (ms) | Reopen + page p95 (ms) | Source / indexes (MiB) | Peak RSS (MiB) | Backup / restore incl. validation (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 / 500 | 0.105 / 0.196 / 3.568 | 0.010 | 1.880 | 1.032 | 0.15 / 0.09 | 17.43 | 12.3 / 12.9 |
| 1,000 / 5,000 | 0.131 / 2.525 / 3.080 | 0.034 | 2.676 | 5.850 | 1.23 / 0.76 | 19.23 | 102.4 / 74.7 |
| 10,000 / 50,000 | 0.138 / 2.126 / 3.342 | 0.045 | 2.350 | 4.123 | 12.21 / 7.59 | 33.76 | 651.9 / 675.3 |
| 50,000 / 250,000 | 0.124 / 2.058 / 3.213 | 0.119 | 1.361 | 11.179 | 62.09 / 38.91 | 33.98 | 8350.5 / 7766.9 |

Current native storage by SQLite object at 10k (bytes; indexes are already in the file size):

- `relation_edges`: 4,345,856.
- `relation_nodes`: 495,616.
- `relations_in`: 2,113,536.
- `relations_out`: 2,076,672.
- `relations_snapshot`: 1,527,808.
- `sqlite_autoindex_relation_edges_1`: 1,859,584.
- `sqlite_autoindex_relation_nodes_1`: 380,928.
- `sqlite_schema`: 4,096.

Fixture SHA-256 at 10k: `99edebea68e76a097843625f0443373deabf7e3354d3fff3fd2d595cb123214a`.

## Historical format, separate evidence

The frozen historical benchmark
(`e0f645cbc87f71bb12eab0478a16dd41c15920d3`, `docs/SCALE_BENCHMARK.md`,
`benchmarks/scale`) documents a **different** published v0.0.2 legacy graph path and
native proposal sample. It reports ~692 ms p95, ~272 KiB related response, ~15 MiB legacy
and ~192 MiB migrated files at 10,000 synthetic identities; its 50,000 stress run reports
4.68 s p95 graph page and ~1 GiB migrated database before the overall run timed out.
The legacy page includes complete component memberships and graph construction.
Those historical figures were **not rerun** and cannot establish a modern improvement ratio or
functional parity. Completed older subseries are not evidence for the missing stress operations.

## Stop and recover

Do not advance an installed claim from this fixture. Separately qualify the focus and exact-source
journey at the hub with two expansions, return, identical accessible list output and hardware
cold boot. Missing authoritative sources, long labels, large blobs, file migration, concurrent
readers, pathological denied prefixes, diverse representative data, exact UI/IPC response,
physical disk failure, Windows and macOS remain outside the slice. No customer behavior was
observed. If the projection regresses, keep expansion off and retain exact scoped direct
reads; do not widen a scope, silently use a full graph or delete data to hit a budget.
