# PRB-083 · Profile relationship interaction before changing it

**Baseline:** 4247c4f71dfd841b32595af6dfe3b177b6523d75. PRB-049 exposes a capped, scoped,
exact-evidence dependency trace. PRB-050 owns the ordered list, with optional lazy Cytoscape.
Its earlier synthetic benchmark grouped JavaScript projection and headless construction together;
it did not exercise the actual SQL or isolate encoding, fixed placement or headless layout.
The authoritative list stays first and available with the canvas off. No renderer, worker,
dependency, SQL query, runtime flag or release behavior changes in this commit.

## What was measured

Seed two separate in-memory SQLite fixtures with 1,024 / 8,192 authorized edges at a high-degree hub
plus bounded child paths, a cycle, and excluded team/product rows. Seed once, switch to SQLite
query-only, and use the same product, cohort, applicability, recorded/effective cutoff and
graph generation throughout. The repeated disposable evidence is not counted as independent proof.
Take 100 timed runs per size after five warm-ups per process. The engine runs to completion before
the separate Node process ingests the bounded JSON, to avoid self-induced contention.

The fixed trace returned 32 paths, 20,019 UTF-8 bytes and 1,023 verified evidence bytes in both
tiers. Each run required the same byte-for-byte trace, including partial/cycle state. The actual
PRB-050 projection capped that same trace to 24 paths / 25 nodes / 24 directed edges and 10,794
projected UTF-8 bytes. The authorized model explicitly leaves no continuation when the
backend trace supplies none. A separate keyset test uses the native repository's real cursor:
first page plus two expansions, 72 unique eligible edges, no foreign/product rows. It measures
the scoped index query path, not a substitute for evidence-qualified traversal or a new UI cursor.

**Host:** shared Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, Python 3.12.16,
SQLite 3.55.0, Node v24.24.0, locked Cytoscape 3.35.0. One run, warm in-memory
data, no process isolation or product/laptop/battery generalization. SQLite timing is
execute/fetch wall time including Python cursor and row conversion. Internal JSON is the time
inside the existing budget-size calls; it is a subset of total engine time, not wire encoding.
Percentiles come from separate series and should not be added or subtracted.

| Scoped phase | 1,024 p50 / p95 ms | 8,192 p50 / p95 ms |
|---|---:|---:|
| Actual engine trace, total | 19.198 / 25.038 | 18.240 / 25.869 |
| SQLite execute/fetch, inside trace | 7.216 / 11.982 | 6.397 / 11.573 |
| Internal JSON budget, inside trace | 6.856 / 11.006 | 6.624 / 11.750 |
| JSON wire encoding, separate | 0.138 / 2.535 | 0.139 / 1.419 |
| Three scoped keyset pages, total | 0.575 / 3.390 | 0.564 / 2.435 |
| JSON decode, Node | 0.080 / 0.331 | 0.102 / 0.303 |
| Authorized list/projection, Node | 0.147 / 1.004 | 0.180 / 0.641 |
| Fixed coordinate calculation, Node | 0.017 / 0.083 | 0.023 / 0.126 |
| Headless Cytoscape create | 0.083 / 0.516 | 0.077 / 0.308 |
| Headless Cytoscape add | 0.441 / 3.403 | 0.498 / 1.529 |
| Headless preset rerun (separate control) | 0.277 / 3.199 | 0.344 / 0.984 |

Both trace tiers made 201 SQLite statements and 39 internal size encodes for this
fixture. Query planning used `relations_in` for the bounded relationship scan and the
node primary-key index for both endpoint joins. The engine maximum was 71.629 / 111.998 ms;
these tails in a shared container are not WebView frame measurements. A separate forced-GC
diagnostic of a retained headless core saw signed Node heap deltas with medians 129,432 / 128,928
bytes (all five samples kept in the report). That is not installed browser heap or a leak test.

**Decision:** no worker layout, canvas replacement or accelerated renderer. Layout CPU is small
relative to the backend in this sample, even in the optional headless control; actual frame cost is
unknown. First investigate preserving byte/omission equivalence while doing less repeated JSON
budget work or batching exact eligible SQL reads. Require an installed matched-input trial
before connecting any measured process time to user-facing stalls. No optimized after-result
is claimed; list-only and graph projections checked the same visible paths.

## Bounds and missing evidence

The deterministic checks reject a stale generation and disjoint scope, preserve original edge
orientation in the headless core, and keep explicit cycle, partial and fallback state. The clock
fixture stops before traversing any edges under its cooperative time gate; it does **not** prove
cancellation interrupts an active SQLite statement or frees queued sidecar work. The existing
client aborts stale results and retains the keyboard list; that is not a new installed focus
measurement. Browser/WebView paint, frame stalls, installed heap, IPC and keyboard-return testing
were not available in this executor. Do not infer them from Node or SQLite. Real multi-user,
large-window graph use is also unverified. No graph enrichment flag is needed to run the harness:
it calls the known sealed synthetic trace directly; no workspace route is enabled.

## Reproduce

From the root, with the existing locked desktop dependencies installed:

```sh
python -B desktop/perf/relationship-engine-profile.py --rounds 100 > /tmp/productbrain-prb083-engine.jsonl
node --expose-gc desktop/perf/relationship-render-profile.mjs < /tmp/productbrain-prb083-engine.jsonl
node --test desktop/tests/relationships-model.test.mjs
```

The two summarized measurements (no original payload or raw fixture rows) are in
`desktop/perf/relationship-profile-4247c4f.jsonl`. The relation model's existing three
tests passed. Revert these reporting and benchmark files to roll back; no production change.
