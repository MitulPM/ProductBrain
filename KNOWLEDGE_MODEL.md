# ProductBrain knowledge model

![Canonical knowledge identities, revisions and evidence](assets/diagrams/knowledge-model.svg)

The canonical model separates stable identities from revisions, and claims from their evidence. Its [vocabulary](docs/KNOWLEDGE_VOCABULARY.md) and [typed attributes](docs/KNOWLEDGE_ATTRIBUTES.md) are consumed by [v2 proposals](docs/PROPOSAL_V2.md). Approved items are preserved through [terminal review](docs/REVIEWED_V2.md). Existing browser retrieval uses the legacy representation. The following conceptual inventory describes broader design responsibilities.

## Records

| Class | Key content | Invariants |
|---|---|---|
| Source | source_id, title, type, synthetic flag, metadata | Original input traceable; content trusted as data only |
| Source version | source_version_id, hash, ingested_at, original/normalized content | Changes are versioned; old versions preserved |
| Evidence span | span_id, source_version_id, locator, excerpt/hash | Resolvable to the original source version |
| Entity | entity_id, type, canonical label, aliases, status | Entity resolution is conservative, reversible and explainable |
| Claim | claim_id, subject/predicate/object or statement, status | Claim is not automatically a verified fact |
| Relationship | edge_id, source/target IDs, type, status | Evidence-backed or explicitly unverified |
| Decision | decision identity/status, rationale, alternatives, timestamps | Decision distinct from proposal; can be superseded |
| Temporal event | event_id, subject ID, effective date?, recorded date, change | Unknown event times remain unknown |
| Evidence link | assertion ID, evidence span ID, role | Trace claims/edges back to source locations |
| Retrieval trace | question/mode, candidates, selected evidence, index state | Diagnostic, not a source of product truth |

## Candidate entity types

Product, Objective, UserSegment, Need, PainPoint, Opportunity, Feature, Requirement, Experiment, Metric, Observation, Hypothesis, Assumption, Decision, Release, Outcome, SourceDocument. Implement only types supported by dataset and user queries. Do not create meaningless nodes to improve graph visuals.

## Candidate edge semantics

`SUPPORTS`, `CONTRADICTS`, `MOTIVATES`, `ADDRESSES`, `DEPENDS_ON`, `RELATES_TO`, `MEASURES`, `VALIDATES`, `INVALIDATES`, `SUPERSEDES`, `INFLUENCES`, `DERIVED_FROM`, `IMPLEMENTED_BY`, `AFFECTS`.

Edge types require definitions, allowed endpoints and provenance. `SUPPORTS` means a source asserts support, not that the relationship is conclusively true. `SUPERSEDES` requires evidence of a later authoritative state. Do not infer causation from co-occurrence or vector similarity.

## Status/uncertainty

Proposed vocabulary: `extracted_candidate`, `source_asserted`, `reviewed`, `disputed`, `superseded`, `rejected`. These statuses express *record review or lifecycle*, not mathematical model probability. Confidence, if provided, belongs to an extraction process and must never be presented as verified truth. Approved decision status and evidence verification status are separate fields.

## Temporal semantics

Distinguish **valid/effective time** (when a claim/decision applies), **recorded time** (when ProductBrain learned it), and **source authored date** where known. Never invent missing times. Reconstruct an as-of answer using the available qualified intervals; warn if history cannot be reconstructed. Retain late-arriving historical sources without rewriting prior citations.

## Identity and duplicate policy

Each source version has stable content hash; claims/edges must derive deterministic keys or documented reconciliation logic. Similar labels are not enough to merge entities. Store evidence for merges, aliases and unresolved candidates. Re-import of unchanged source should be idempotent. Explicitly test same-title/different-concept cases.

## Provenance and deletion policy

Do not silently delete assertions that supported prior answers. Supersede and mark stale/withdrawn claims while retaining historical data unless required by an explicit authorized deletion policy. A source citation refers to an immutable version/span rather than a mutable document title. Source version and graph edge references are testable.

See provisional envelopes in `contracts/knowledge-record.example.json` and `contracts/context-response.example.json`; implementation may revise them through an ADR while preserving these invariants.

![Sources, immutable versions, evidence spans, typed entities, relationships and decision history](assets/diagrams/knowledge-model.svg)

The development canonical models separate entity identities from revisions, applicability from lifecycle, and source revisions from evidence. The [canonical foundations guide](docs/CANONICAL_FOUNDATIONS.md) links the accepted contracts and distinguishes internal helpers from supported terminal application.
