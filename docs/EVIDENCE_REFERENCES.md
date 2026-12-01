# Internal canonical evidence references

[evidence.py](../productbrain/evidence.py) validates supplied source material. It has no production caller and performs no filesystem access, retrieval, persistence, provider call or source reconciliation.

## Identity and compatibility

| Concept | Representation |
| --- | --- |
| Logical source | Stable `source_id` within the supplied source identity namespace. Proposal-local source IDs bind spans to supplied snapshots inside one proposal and do not become global IDs. |
| Revision | Immutable `version_id` for that source. A revision may hold classification, synthetic marker, origin and a PB-006 historical basis once established. |
| Content | Exact bytes held once per supplied `SourceRevision`, with optional expected SHA-256. File provenance can include original relative path and inclusive source coordinates. |
| Passage | A locator within one revision. Two identical quotations at different lines remain distinct loci. |
| Reference | Source ID, exact revision ID, typed locator and quoted wording, with optional expected hashes and legacy origin. Its stable passage-based ID excludes the quote and hash. Bad verification input cannot change the underlying locus. |
| Assertion and relationship | An assertion can use any number of references. Evidence role and epistemic status belong to the assertion relationship. They never alter citation identity. |
| Lineage | An explicit declaration about distinct references or revisions, with supporting material where required. |

`legacy_reference` reads the citation's existing source ID, version ID, `span_id=text`, `locator=$.text`, exact quote and optional file provenance. It preserves `version_id#text`. `legacy_revision` takes the immutable store row and uses its exact text and, when present, its full proposal snapshot and original digest and coordinates. It preserves legacy synthetic marker and kind. The opaque version ID is a hash of the stored JSON payload, not a SHA-256 of original file bytes. A legacy import without full snapshot provenance resolves the exact stored text and reports the raw file fingerprint as unavailable. It cannot recover unstored original bytes, document revision lineage, a global source ID, or a previously unknown system receipt/scope. The legacy adapter does not invent a PB-006 basis. The v1 agent-span identity is already granular per item/span; future normalization must preserve it as a compatibility locator even when several records share an original file.

Native line-range IDs are derived from the exact source ID, revision ID and locator coordinates. They are internal and not published proposal IDs. Store and API resolution continue to look up the existing exact version through `Store.source`, the source endpoints and CLI. The source reader and Answer citation verification are unchanged. The two schema copies and production Agent Skill still govern v1.

## Deterministic resolution

`resolve(reference, revisions)` looks up only the supplied exact source/revision pair. A missing pair is `missing_revision`, even if another version is present. An inconsistent mapping is `identity_mismatch`. Expected fingerprints from the revision and reference, when supplied, must both match SHA-256 of exact content bytes. A mismatch stops verification. With neither fingerprint, a citation can resolve while integrity remains `unavailable`. A matched supplied fingerprint does not independently authenticate whoever supplied it.

Content is decoded as strict UTF-8. SHA-256 is computed before decoding or any presentation. LF, CRLF, decomposed Unicode, blank lines and trailing bytes therefore matter to content identity. For a `line_range`, use v1's Python `splitlines()`, one-based inclusive integer coordinates and LF joining for the selected lines. This convention removes line terminators and creates no extra line for a single terminal newline. Empty or reversed/out-of-bounds ranges and bool coordinates fail. A selected blank line can yield an empty quote under the internal locator. That does not change v1 proposal rules about non-empty quotations. JSON `$.text` instead matches stored text exactly, preserving its original stored breaks. Legacy agent source coordinates are checked against the snapshot. Display text can wrap or highlight without changing the underlying passage. An optional quote hash verifies SHA-256 of the quoted UTF-8 text under that locator, not the hash of a slice of file bytes that still includes its terminators.

The result reports source existence, content integrity, locator status and quotation status separately. Unsupported locator kinds, invalid ranges, malformed UTF-8 and quote mismatches produce explicit results, rather than substituted text. Resolution establishes only the specified structural facts. Historical eligibility is separate, semantic support requires future assertion-aware analysis, and neither establishes factual truth, credibility, causality or authority.

## Historical resolution

Exact reference resolution never sees a cutoff. `evidence_eligibility` verifies the reference, then delegates to PB-006 with the supplied historical basis. A missing or failed reference stays unresolved. Missing basis, unknown effective interval or incomparable scope stays unknown. A recorded-later version can resolve exactly and still be ineligible for an earlier view. Source-reported dates never substitute for the system-recorded cutoff. A caller must supply real system receipt, effective interval and scope when actually known.

`select_source_revision` is a separate operation over explicitly supplied candidate versions and predecessor basis. It uses PB-006 instead of picking the newest file. Eligible corrections can inform a retrospective view without redirecting the original reference. Multiple eligible heads preserve ambiguity. Unknown basis stays unresolved and blocks selection rather than filling it with inferred dates. No result silently redirects an exact citation to the selected revision.

## Corrections, roles and scope

A declared `EvidenceLineage` can identify `same_revision`, `revision`, `correction`, `repeated`, `derived`, `independent`, or `unknown`. Replacement/revision direction is newer subject → older related reference. Repetition or derivation direction is downstream reporting → originating passage. Independence is a documented classification between observations, not an inverse edge. A correction needs two revisions of one logical source and supporting references. The subject and related locators identify the affected passages, not every passage in either revision. A supplied effective interval, system receipt and uncertainty state when and where the declaration applies. Declared repeat, derivation and independence also need an explicit basis. A validator cannot prove the semantic claim merely because a pointer is supplied. It checks structure, not a graph-wide provenance chain. A new revision can add information without being a correction.

Different paths, hashes, wording or source IDs do not establish independent observations. Multiple references to one passage, different passages from one revision, versioned changes, reporting of the same observations and independently collected evidence remain distinguishable. Where lineage is absent or uncertain, report unknown. No deduplication, scoring, conflict detection or strength calculation occurs.

Use PB-005 `SUPPORTS` for supporting and `CONTRADICTS` for documented challenging assertions under its comparability requirements. Lesser counterevidence may need a contextual claim rather than that predicate. Use `DERIVED_FROM` where origin is established. Contextual, methodological and limiting roles are interpretations on assertion context or cited qualification, not new persisted reference fields or predicates. An unresolved relationship stays unresolved. The same reference can support one claim and limit another.

Keep applicability on the relevant sourced assertion or historical basis using PB-004/005. Use the measurement structure for population, denominator, observation window and definition. A reference supplies traceability without broadening scope. Operational context, publication, observation and source-reported time may stay in the authoritative source metadata or measurement payload. No evidence object copies the source snapshot or defines a competing registry.

## Relay development and follow-up

D041's 12 of 80 and D042's correction to 8 of 80 retain distinct exact citations. Independently reported D043's 10 of 80 remains distinct and unreconciled. D022/D023 repeat ticket R-17. D030 is effective in May and received in August under the fixture clock. D068 is undated. D015 and D031 illustrate why denominators, period and cohort matter. Formal partition tests use synthetic illustrative domain declarations; this corpus does not establish a closed population partition. Tests use only development material and caller-supplied fixture clocks.

Future lookup should index the immutable revision and locator once. Backlinks index referencing assertions rather than duplicating the source. Revision comparisons group the exact references by version; lineage is a separately navigable set of explicit declarations. Context and the inspector should request bounded passages and batch integrity checks without loading all documents. Actual tables, plans, caching and performance measurements remain downstream.

- **PB-008:** choose a versioned additive representation with explicit source identity, exact locator and byte/quote fingerprints. Bound total payload, source bytes, quotes and links. Validate cross-record references, authorized paths and identities. Distinguish missing, proposed and established lineage and record scope/time/uncertainty without collapsing historical clocks. Specify legacy projection and reject unknown locator kinds clearly. Require exact evidence and clearly separate structurally valid proposals from human approval.
- **PB-009:** design revision and passage lookup, logical source mapping and backlink storage. Preserve old v1 identities, support source hashes separate from serialized payload IDs, and verify exact mapping through projections.
- **PB-010:** bind evidence and lineage to the approved item set and snapshot. Preserve atomic receipts, replay and exact historic references. Review neither changes epistemic status nor proves independence.
- **Later agent workflow:** read authorized exact bytes, preserve original fingerprints and source-reported time, identify inclusive spans and observed context, distinguish wording from inference, include documented lineage with uncertainty, and stop at human review. Reuse the accepted v2 representation when it exists. The published Skill is unchanged.

Remaining questions include how existing per-item span identities map to canonical file revisions, which lineage claims need direct approval, and how to represent corrections aimed at an assertion whose exact older passage is unknown. Corrections without known endpoints remain unresolved here. Competing policy authority, correlated exclusions and effective withdrawal timing also remain open under PB-006.
