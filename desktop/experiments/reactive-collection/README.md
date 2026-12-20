# PRB-082: React collection qualification

Baseline: ProductBrain `4247c4f` already has an owner-scoped Product Explorer, stable identities, paged rows, and scope/epoch guards. Its desktop lock includes React and TanStack Table, not TanStack Query, TanStack DB, or Virtual. This study does not change the application or install any new application dependency.

## What was compared

The same 10,000 synthetic objects, common aliases, cohort filter and stable row IDs were rendered with React 19.3.1 on a 1000×760 viewport. Strategies: render every record, 32-row paging, or a 20-row window with four rows of overscan on each side. They share the same in-memory filter, scope and selection model. This is not a benchmark of the installed ProductBrain route, SQLite paging, TanStack Query/DB, a third-party virtualizer, or WebKit.

The browser run uses five fresh browser contexts per strategy and twenty warmed filter commits (alternating the full set and a common alias). Mount and filter numbers measure a synchronous React update and a layout read, not latency to final paint. Memory is CDP JS heap sampled after a requested GC; it excludes browser/renderer RSS, native graphics, and SQLite. Timing varies with shared host contention; use the order of magnitude and observed row counts rather than treating millisecond differences as a guarantee.

The last context per strategy also applies the common alias, selects Annual, reverses the sort, jumps to page-two index 32, inspects and returns, and verifies the same focused visible row. It edits a local note, refreshes source rows, switches products while a delayed old response arrives, then returns to the original product. It asserts that the old scope never flashes and that the authoritative refresh does not overwrite the separate draft. The Node tests additionally check dropped, crossed and duplicate inputs and revocation of only the affected presentation scope.

Executed on shared Linux 6.18.64 x86-64, Node 24.24.0, React 19.3.1 and Chromium 158.0.8127.0. Raw samples: [browser-results.json](browser-results.json).

| Strategy | Mounted rows | Row render calls on scoped refresh | p50 mount + layout | p50 filter + layout | Post-GC JS heap p50 |
|---|---:|---:|---:|---:|---:|
| Render all | 10,000 | 1,000 | 1,022.6 ms | 215.3 ms | 10,722,052 B |
| Page 32 | 32 | 32 | 49.3 ms | 6.9 ms | 4,905,572 B |
| Fixed window | 28 | 28 | 56.5 ms | 6.1 ms | 4,903,184 B |

All three passed the synthetic interaction assertions, including that the focused row was **visible** after Page Down, inspection return, and returning from the crossed product. The Node scope tests passed 2/2. Small differences between the bounded strategies changed direction during an earlier run and should not drive architecture.

## Decision and next qualification

Keep the simpler existing paginated path. Rendering every row is not a credible default at this size. The fixed window reduced mounted rows modestly relative to pages, but does not justify a production cache, new runtime, or more complex focus semantics on this evidence alone.

If an installed Product Explorer profiling run misses its budget, compare the unchanged cursor-backed route with an isolated pinned TanStack Query read-cache variant over the same authorized SQLite data, then test Virtual only if render/layout is the bottleneck. Test TanStack DB separately only if synchronous derived selectors remain costly. Preserve exact IDs, grant generation, AbortSignal/late response gating, local case drafts, an accessible list fallback and keyboard focus under revoked/switched scope. Record cold/warm p50/p95, DOM counts, heap/RSS, payload, and end-user time on installed Linux/WebKit before adoption. Neither Query nor DB was installed or executed in this study. The rollback here is deleting this experiment directory; no product state was written.

## Reproduce

Use the repository's existing desktop lock dependencies. The browser runner can be installed in a separate scratch directory: Playwright 1.66.1 was used. Its Chromium CDN returned 403 in this environment; the executed fallback was `@sparticuz/chromium` 158.0.1 (reported browser version 158.0.8127.0). Neither package belongs in the application manifest.

```sh
node --test desktop/experiments/reactive-collection/selection.test.mjs
NODE_ENV=production node --expose-gc desktop/experiments/reactive-collection/server-profile.mjs
node desktop/experiments/reactive-collection/build.mjs /tmp/pb-prb082-collection-trial
PRB082_PLAYWRIGHT=/absolute/temporary/node_modules/playwright/index.mjs \
  node desktop/experiments/reactive-collection/browser-profile.mjs /tmp/pb-prb082-collection-trial
```

With a separate Chromium executable, also set `PRB082_CHROMIUM` to that path and, if needed, pass its arguments as a JSON array in `PRB082_CHROMIUM_ARGS`. The static render command is a separate Node proxy, not a browser metric.
