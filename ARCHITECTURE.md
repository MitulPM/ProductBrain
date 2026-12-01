# ProductBrain architecture

![Local interfaces, authoritative stores and derived projection](assets/diagrams/architecture.svg)

The React workbench and loopback API use the legacy version store for retrieval and v1 proposal workflows. The CLI also validates v2 proposals and offers interactive review. Approved v2 records and receipts are authoritative in SQLite. The product-scoped projection combines compatible legacy records and native v2 knowledge and exposes its freshness state. See [storage and recovery](docs/KNOWLEDGE_PROJECTION.md).

## Conceptual responsibilities

```text
Authorized local files / structured records
  -> intake & format validation
  -> versioned source store + source spans
  -> normalization + candidate extraction / entity resolution
  -> canonical evidence-backed knowledge model
  -> [semantic index] [graph adjacency] [temporal history]
  -> query understanding & retrieval strategies
  -> evidence ranking + bounded context builder
  -> (grounded human answer | structured context response)
  -> evaluation and diagnostic instrumentation
```

## Component contracts

1. **Source intake:** receives bounded supported formats; content hash/version; source metadata; parse failures; strict provenance. Must not execute embedded instructions.
2. **Canonical knowledge store:** authoritative source versions, spans, entity identities, claims, edges, evidence links, timestamps and status. Generated retrieval indexes are rebuildable from canonical data.
3. **Extraction & resolution:** candidate evidence records, explicit ambiguity and review status; repeated processing does not create uncontrolled duplicates; prompt/model adapters isolated.
4. **Retrieval adapters:** keyword baseline, vector similarity, optional hybrid, graph expansion, temporal-aware strategies; same evaluation questions across methods; no ungrounded cross-links.
5. **Temporal resolver:** filter or reconstruct by effective/as-of date and recorded time; preserve supersession chain; return unknown when evidence lacks dates.
6. **Context builder:** query-aware ranked evidence under budget, preserving citations, evidence status, conflict groups and historical qualifier.
7. **Answering:** answer only based on context, mark uncertainty, show source references; if insufficient evidence, abstain with helpful explanation.
8. **Client interface:** local CLI, API and/or minimal web experience (choose deliberately); documented versioned structured context response independent of UI.
9. **Evaluation:** reference corpus, gold judgments and isolated baselines; traces link answers to evidence; artifact output includes metrics, latency, costs and error categories.

## Knowledge update sequence

- Receive document with identity, hash, import metadata.
- Validate, parse, segment; preserve original and normalized spans.
- Extract candidate assertions and temporal references; resolve identities conservatively.
- Commit canonical records with source provenance and statuses; retain old versions.
- Update/rebuild indexes and report sync status; failed index updates must not silently yield stale answers.
- Query historical and current states after update, asserting both remain available.

## Error strategy

Invalid format → explicit rejection and no corrupt write. Partial extraction → status and retryable provenance. Ambiguous entity → unmerged candidate. Conflicting evidence → retain both and surface conflict. Missing timestamp → unknown, not guessed. Index desync → observable unhealthy/stale result or safe rebuild. Model offline → clear retrieval-only fallback or error; never invented answer.

## Core interfaces (conceptual)

- `ingest(source, metadata) -> import_report`
- `upsert_candidates(source_version, candidates) -> adjudication_report`
- `retrieve(question, mode, as_of?, budget?) -> evidence_set`
- `build_context(evidence_set) -> context_package`
- `answer(question, evidence_set) -> cited_answer_or_abstention`
- `evaluate(dataset, strategies) -> reproducible_report`

See the [published interchange contracts](contracts/README.md) for implemented interfaces and formats.

## Architecture decision criteria

Evaluate 2–3 coherent minimal combinations against: graph traversal/temporal integrity, semantic retrieval support, local setup simplicity, reproducible tests, observable costs, maintainability, portability, and ability to demo without cloud deployment. Favour a modular monolith unless evidence supports additional services. Log each decision in `docs/DECISIONS.md` with approved/proposed status.

## Future integrations

Provide context via an independent schema and stable source references. Future ProductLab analysis artifacts can arrive via the same sanctioned ingestion boundary and remain explicitly labeled; ProductCraft can consume bounded contexts. Neither is a dependency or architectural mandate.

## Reference implementation

The SQLite version store validates input before insertion and holds one immutable payload per content hash. The payload carries explicit annotations for its evidence span. A query derives retrieval vectors and graph adjacency from a consistent read of canonical versions. This keeps the reference index portable and avoids an independently persisted stale index. The CLI and loopback HTTP interface call the same store and retrieval engine. Evaluation uses an isolated temporary database so synthetic tests leave a reviewer's knowledge intact.

## V4 conversation boundary

The browser, CLI and HTTP adapter call a shared optional Answer service. Retrieval reads immutable scoped evidence before any provider request. Consent is scoped to that request, including any recent questions sent from its conversation. The response service round-trips immutable references and validates exact support quotes. Model-generated paraphrases and interpretations carry a review label. A provider refusal, unconfigured provider or rejected claim can return local Evidence. Answer generation has no canonical write path.

Explicit migrations 2 and 3 preserve legacy authority and add a product-scoped projection plus authoritative native v2 records. Legacy writes mark derived knowledge stale. Interactive v2 review refreshes it under lock, rechecks authority in the apply transaction and writes a native receipt. [Storage and review](docs/REVIEWED_V2.md)
