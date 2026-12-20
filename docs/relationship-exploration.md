# PRB-050 · Bounded relationship exploration

**Before:** The pinned desktop tree did not expose an advanced graph. The existing relation and impact work provides directed facts; a visualization cannot grant access, infer a new relationship, or turn omitted paths into “no impact.”

**Adapter:** Mount `Relationships` with a stable `read` function after the owner-authorized caller binds product, authority generation, graph snapshot, recorded cutoff and effective cutoff. Use `pageFromAuthorizedTrace` for the PRB-049 result plus exact authorized node labels; trace-only endpoints without labels stay omitted. The adapter checks the response snapshot and cutoffs and retains the real arrow direction even for incoming traversal. Repository authorization and exact citation routing belong to the caller. A missing cursor stays missing, and direct-only or partial results stay explicit. Nothing calls remote services.

The default accessible ordered list owns selection and pinning. On wide screens the optional Cytoscape canvas lazily mirrors exactly the same loaded paths. The graph uses non-animated preset placement, adds graph elements without replacing current ones, and visually distinguishes rules and outcomes. If the module fails to load, the ordered list remains available. Passing `enableGraph={false}` keeps the bounded list and citations only. The separate `RelationshipsFixture` is intentionally fictional; requiring a verified ordinary endpoint prevents it from being shown as production relationship data.

## Verification (synthetic, no installed claims)

`cd desktop && npm run typecheck && node --test tests/relationships-model.test.mjs && node perf/relationships-tier.mjs`.

| Real fixture entities created | Query/merge + headless graph p50 | p95 | Inspected/loaded edges | Unloaded records |
|---:|---:|---:|---:|---:|
| 10,000 | 7.80 ms | 21.91 ms | 72 | 9,927 |
| 50,000 | 6.72 ms | 21.91 ms | 72 | 49,927 |

One Linux Node 24.24.0 run with 20 measured repetitions after one warm-up. Each repetition creates a headless Cytoscape instance, reads an initial scoped page plus two bounded expansions, projects the authorized path list, and adds unique graph nodes and edges. Current page payload at the end was 8,833 / 8,834 JSON bytes. This measures neither browser/installed paint nor engine IO. A disposable Vite fixture build emitted Cytoscape only in the opt-in graph chunk (443.04 kB minified, 140.19 kB gzip). No alternative renderer was benchmarked against this incomplete evidence.

The negative tests cover a cycle, an unauthorized label, stale authority/cursors and time cuts. Keyboard/mobile/manual WebView qualification at 1280 and narrow width, real high-degree snapshot benchmarking and the installed PRB-049 authority/read adapter are pending.

## Guarded packaged replay

`--draft-smoke-relationship-graph-ui` additionally requires the private Linux smoke marker before it can run. The native command verifies the packaged engine, launches it with no workspace writer, and returns one bounded synthetic proof packet. The engine seeds SQLite in memory and reads back two exact receipts. In the WebView, the first stage uses that real trace through the PRB-049 adapter; the second uses the labeled bounded hub fixture. The fixture checks directed ordered paths, exact evidence return focus, two capped expansions, Cytoscape/list element parity, the compact ordered list, and Back/fallback focus. It only emits fixed boolean marker fields. The Linux test rejects a missing marker and asserts no workspace exists after the replay.

The harness requests 1280px and then 390px. This is a programmed WebView test, not visual review or real product data. Until the packaged check passes in native CI it remains pending. No ordinary authorized relationship route or writer was added.
