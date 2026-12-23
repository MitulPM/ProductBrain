# Scoped dependency impact (PRB-049)

Source baseline: `8c26fec`. The previous `Relations.trace` was bounded and scope-aware at cohort level but interpreted stored outgoing dependencies without consulting validity, recorded-clock revisions, or whether a cited passage actually exists. Its five focused relation/history tests passed before editing. The old API and fixture remain available and unchanged; do not treat its path as verified consequence.

`dependency_impact.trace` is an internal read-only composition of `Relations.page`, `History.view`, and `EvidenceStore.passage`; it introduces no storage schema, new predicate, permission, or public API. A validated workspace caller must supply the owner-scoped stores and `ImpactQuery`. Recorded assertions for relations are keyed by the immutable relation edge id, reference the same original evidence, and carry the effective interval. The helper confirms the exact citation bytes exist and fit budget; it does not infer meaning from those bytes or prove that a downstream behavior will occur. In a concurrent owner integration keep graph/history/evidence consistent under existing scoped read transactions. No unscoped graph data should be supplied to the adapter.

- `source DEPENDS_ON target` is a direction, not a causal assertion. Downstream reads incoming dependencies (guest → seat → billing) while retaining the original source/target order in each receipt. Upstream reverses the traversal, never the stored direction.
- Product and cohort scope use existing indexes. Proven applicability is exact scope-key equality, which is intentionally conservative while conjunctive/exclusion scopes are not represented on the graph. Unknown, incompatible, contrary or future evidence does not produce a positive dependency.
- Use explicit effective time and recorded cutoff separately. Multiple eligible assertions, an unknown interval, absent exact proof, and stale graph generation do not produce a positive hop. The result identifies the omission by already-visible endpoint, never includes a hidden peer or its source.
- `edges_examined` counts bounded scoped rows processed, not SQLite pages or hidden rows visited. `evidence_bytes` counts exact bytes loaded and admitted across hops; exact-revision length preflight skips over-budget rows before opening the BLOB. `payload_bytes` is serialized UTF-8 size. Per-query depth, fanout, edge, evidence, payload and soft time caps are separate. SQLite SQL and evidence-store calls are synchronous; dispatch to an owner worker rather than assuming the soft deadline interrupts a backend query.
- `partial` and `omitted_frontier` make gaps visible. A width cap may cut off eligible edges because the original SQL filters cohort first and additional history/applicability validation happens during the bounded candidate scan. No omission means no additional *candidate in this bounded trace*, not a conclusion that no product behavior is affected. An endpoint on the depth boundary is conservatively marked even when it might have no further links. To expand, issue a new explicitly scoped query at the original generation; there is no bearer cursor or renderer permission escalation.
- With inference disabled, only immediate relationships with exact scope, an applicable recorded assertion, and readable original evidence appear. Direct associations are labeled recorded relations, never additional dependency paths. No write, approval, or permission change occurs.

Local, disposable proof:

```sh
python -m unittest tests.test_dependency_impact tests.test_scoped_relations tests.test_history_clock
python -c 'from engine.python.dependency_impact_fixture import exercise; print(exercise())'
```

The fixture uses the actual engine stores over in-memory SQLite with synthetic, scoped evidence. It covers exact two-hop billing, unrelated cancellation, foreign tenant, incompatible scope, late record, future-effective, expired or unknown intervals, absent proof, a cycle, stable replay, truncation, stale generation and direct fallback. These source tests are not an installed WebView test. The owner IPC/actual graph-source binding and separate Relationships presentation (including high-degree repeated-expand focus and identical small-screen list semantics) need their own marked installed run. Historical graph/API capabilities are unchanged. Rollback is removal of this helper/tests; no data migration or format change is introduced.

### Unsaved alternative preview

The ordinary private-model editor can now preview one proposed outcome and its
explicit overlapping-cohort exclusion before the owner saves a variant. It
reuses the exact selected approval, confirmed model inputs, deterministic
private variant evaluator, and bounded direct-link review. Changing the
alternative or cohort exclusion updates the preview without writing a variant,
draft, evidence, decision, or authority record. The current approval and exact
scope are rechecked; a changed basis or invalid option hides the previous
result. Only the latest input's response is displayed. Keyboard focus remains
on the input, and an explicit save is still required to retain a private
variant. Loading and previewing the explicitly mapped model is read-only. Explicit Save retains
the reviewed mapping and variant in one SQLite transaction with a stable
attempt; the historical owner-only model/fork API remains unchanged.

Rows describe assumptions (selected case, overlapping modeled cohort,
recorded protections, unknown cohort, and different extent), not observed
customer effects or actual membership. Exclusions and preserved simulated
wording do not establish unaffected customers or fulfillment of protections.
Direct links describe the reviewed baseline rather than predicted downstream
effects. The existing exact-source Impact review remains the location for
citation inspection; incomplete links stay disclosed. Neither this preview nor
a saved variant changes approved knowledge, grants model/host access, measures
customer outcomes, or establishes a complete causal impact analysis.

The real local SQLite/ordinary browser witness covers explicit input changes,
no variant write, late-response isolation, corrected evidence, foreign scope,
the existing two-variant workflow, and 1280/320 layouts. Hosted native
qualification and observed customer value remain separate.

The separate required hosted marker `PRODUCTBRAIN_ORDINARY_UNSAVED_WHAT_IF_TRIAL_PASS`
checks the actual ordinary keyboard model review, outcome and overlapping condition
controls, exact scoped simulated rows, restored focus, absent private journal and
unchanged approved/draft/evidence bytes before Save, and rejection of prior
approved receipt/foreign draft scope by the installed owner. It restores the
original control state before the existing two-variant native comparison,
expiry and discard proof. Late reply ordering remains separately exercised in
the ordinary browser with real SQLite results; the native marker does not
simulate stale network responses or establish observed customer behavior.
