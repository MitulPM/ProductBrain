# Engineering standards

Read the relevant source, tests and callers before editing. Reuse an existing mechanism when it fits, and explain changes to shared contracts in the specification or PR. Verify dependency APIs against the lockfile and installed versions. Use the [recorded decisions](../DECISIONS.md) for design rationale.

| Area | Implementation and ownership |
|---|---|
| Application boundaries | `productbrain/web.py` serves HTTP and the built UI. `productbrain/__main__.py` owns CLI arguments, structured output and exit statuses. Both delegate to the same domain modules. Preserve the [HTTP](../API.md), [CLI](../CLI.md) and [machine-readable](../../contracts/) contracts. |
| Python services | `store.py` owns records and queries, `proposals.py` owns proposal validation and transactional review, and `migrations.py` owns schema upgrades and backup. Use parameterized SQL for values and validate at the I/O boundary. Keep errors actionable and log only necessary context. CLI JSON and intentional diagnostics are part of the interface. |
| Evidence and time | `retrieval.py`, `context.py` and `workbench.py` serve scoped retrieval and views. Preserve source versions, exact evidence spans, and effective versus recorded dates. `answers.py` isolates optional generation; `semantic.py` isolates local embeddings. Synthesized claims do not update stored knowledge. |
| React and TypeScript | `web/src/app/` owns the shell and route state. Feature modules own scoped workflows and consume the typed API in `web/src/lib/api.ts`. Use `useResource` and the shared Query client for server reads. Keep request scope in cache keys and preserve cancellation and invalidation. |
| UI system | Reuse registry-backed primitives under `web/src/components/ui/`, shared controls, and semantic tokens in `web/src/tokens.css`. Keep feature-specific composition near its route. Preserve keyboard operation, focus return and native link, input and dialog semantics. |

Follow surrounding Python style. Use Ruff for the configured correctness lint and check formatting on new Python modules. Avoid repository-wide formatting changes in feature reviews. Use the frontend typecheck, lint and lockfile scripts. Record reasons for dependency or lockfile changes, including compatibility and distribution implications. Remove abandoned debug output and commented-out experiments. Keep actionable TODOs and deliberate diagnostic output when they serve a clear purpose.

For recurring defects, fix the cause, add a regression test and update guidance if the failure exposed a reusable rule. Record a new decision only for a significant deliberate change. Existing decisions live in [DECISIONS.md](../DECISIONS.md).
