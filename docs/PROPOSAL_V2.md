# Standalone graph proposal v2

Use the [versioned schema](../contracts/graph-proposal-v2.schema.json) to construct a bounded JSON document and the standalone Python validator for structural and semantic checks. Production Graph Updates, CLI, HTTP and the Agent Skill still accept v1. PB-008 adds no v2 preview, apply, route, or application capability.

```sh
python -c 'from pathlib import Path; from productbrain.proposal_v2 import validate; import json, sys; print(json.dumps(validate(Path(sys.argv[1]).read_bytes()), indent=2))' contracts/examples/proposal-v2-minimal.json
```

On untrusted files, callers should read at most 2,000,001 bytes before calling the bytes API. A response is an object. For v2, inspect `status`; the demonstration command prints it and does not set a machine exit status. Valid v1 bytes on this standalone boundary delegate to the original result envelope. Strict UTF-8 and bounded parsing here do not replace existing production request handling.

## Examples

| Artifact | What it demonstrates | Standalone result |
| --- | --- | --- |
| [Minimal](../contracts/examples/proposal-v2-minimal.json) | A Relay observation, one authorized snapshot and one exact passage | `valid` |
| [Comprehensive](../contracts/examples/proposal-v2-comprehensive.json) | An assumption with evidence, comparative pilot outcomes, a scoped decision and revision, scoped supersession, a deferred alternative, correction, repeated evidence and unresolved lineage | `valid` |
| [Incremental](../contracts/examples/proposal-v2-incremental.json) | One change against a named decision and prior revision, with a base token to be verified against a workspace | `requires_workspace_verification` |
| [Invalid quote](../contracts/examples/proposal-v2-invalid-quote.json) | Structurally valid JSON with fabricated wording | `invalid`, `EVIDENCE_QUOTE_MISMATCH` |

All source snapshots in the examples come from synthetic Relay development files. Source labels and exact UTF-8 hashes are validated. The incremental example's target workspace IDs and token are illustrative, explicitly unverified references. No holdout material is required.

## Envelope, identity and updates

Require `schema_version: "2.0"`, `proposal_id`, `product_id`, and `scope` with a label and authorized relative path claims. Include at least one entity, entity revision, claim, relation or lineage item; arrays not needed for the proposal may be omitted. New knowledge still needs evidence. A new local source and passage are needed only when the evidence is supplied here; a reference to an existing immutable workspace revision can leave the snapshot out.

Every row has a globally unique `item_id` for review and dependency calculation. Separate category-specific IDs identify the logical entity, proposed immutable revision, claim or relation. Source rows have both logical source ID and version ID. Several source versions can share the logical ID. A new version or entity revision may link an explicit `previous` ref. Local predecessors must match identity and cannot form a cycle. Dependency or supersession graph cycles are not traversed by standalone validation. Apply and temporal interpretation are later work.

In reference objects, `{"kind":"local","id":"entity-manual-review"}` names an item in the proposal. A workspace object names an exact existing ID and explicitly declares product. Entity references include the claimed canonical `entity_type`; source references include the logical `source_id` and use `id` for version. Predecessor workspace entity revision references use the exact revision ID. Other metadata on a reference is rejected. A declared type, role, product or base revision is a claim to verify, even if well-formed. The existing-ID formats do not prove workspace authority. Local reference category and type are checked. Canonical string reference fields inside attributes and scope use `local:<item_id>` or `workspace:<id>`; their enclosing product and expected category must be checked for external targets.

An omitted entity, relationship, or attribute leaves existing knowledge unchanged. Records have no deletion or withdrawal instruction. For proposed revisions, omission leaves the value unchanged; a supplied value proposes replacement, and a permitted explicit null marks unknown rather than deleting the field. The eventual application contract must define how these operation intents are reviewed. Ground relationships in references instead of repeating assumption names or relationships in text fields. PB-003–007 concepts can be carried without new types or predicates. Represent a deferred alternative with a cited claim about the decision; model a test, event and learning through existing evidence, experiment/observation and claims. Record a cohort in scope, a constraint in acceptance context or a requirement, and a success criterion in its existing typed field. A more expressive alternative-role contract requires separate approval.

## Semantics and evidence

The schema is generated from the accepted vocabulary, field mappings, scope axes, measurement kinds and lifecycle labels. Canonical Python helpers check semantics after the structural boundary. This rejects unsupported types and predicates, incompatible attributes, invalid units and temporal ranges. Unspecified, universal and restricted scope retain their PB-004 shapes. Relationship scope is independent of endpoint scope. Correlated exclusions and population discovery stay outside the model. PB-006 intervals use `precision`, `start`, `end` and optional `event`; bound tokens are `open` and `unknown`. Day and offset-qualified instant precision stay separate. Source rows may declare `source_reported_at`. Proposal bytes never establish system receipt, reviewed state, preview approval or applied status.

Supply source content once per local revision. Reusable evidence rows reference the version and a one-based inclusive locator. The quote joins logical lines with LF per PB-007. Validate actual UTF-8 byte integrity before checking passage and quote. Multiple items may cite one evidence item; a duplicate locus must be consolidated instead of supplying competing quotes. Legacy `$.text` is supported only as a workspace locator for the exact version and legacy source ID. Its established `version#text` identity and original per-item source/line provenance must be retained and resolved by PB-009/010 without rewriting IDs. Local snapshots require a line range. No legacy IDs are synthesized. Workspace-only quotes, historical eligibility, file authorization and external existence remain pending. A supplied quote hash can still be checked against the supplied text.

Lineage identifies affected passage references and basis where required. A correction relates an updated and prior revision of one logical source. Repetition, derivation and independent collection need their own declared basis. Unknown independence stays unknown. Validation never implies truth, support, approval or independence. The Relay examples D028, D030, D041–043, D022–023, D015 and D047 exercise scoped replacement, delayed evidence, corrections, differing counts, repeat reporting, differing denominators and unknown effort.

## Resource limits and diagnostics

| Boundary | Limit and rationale |
| --- | --- |
| Serialized bytes | 2,000,000, aligned with the current HTTP body limit as a conservative standalone ceiling. There is no v2 HTTP transport. A future wrapped request needs its own envelope allowance. |
| Individual/total snapshot bytes | 80,000 per snapshot matches v1's snapshot scale while counting actual UTF-8 bytes. 1,600,000 total reserves space for quotes and metadata within the total ceiling. |
| Counts | 100 per source, entity, revision, claim, relation or lineage collection, in line with current v1 intake batches. Up to 500 passages permits multiple spans per source. Any array is capped at 500, scope path list at 100 and each axis list at 32. Evidence linked to each item is capped at five, preserving the existing review scale. |
| Shape | At most 14 JSON levels, enough for revision → measurement → population → axis without allowing arbitrary recursive data. Snapshot labels are at most 300 characters. Most text/quotes cap at 1,200, names and labels at 160. IDs cap at 192 to fit canonical/namespaced immutable references. |
| Diagnostics | Up to 32 records including truncation. No source bytes or unverified external record data are echoed. Configured field bounds and canonical helper messages are represented through short repair instructions. |

These are intake bounds, not a claim about persisted graph scale. Use successive bounded proposals for larger knowledge construction. Batching orchestration and performance measurement stay downstream.

A result has `status`, deterministic `diagnostics`, dependency mapping and a SHA-256 of the original structurally accepted proposal bytes. JSON formatting changes the digest. Structural checks report the first error. Validation diagnostics have a stable code, JSON Pointer path, optional item ID, message and severity. Any error produces `invalid`, including errors beyond the diagnostic cap; workspace issues yield `requires_workspace_verification` without granting approval. Warnings alone do not make a v2 proposal invalid. Reject duplicate JSON keys, non-finite values, unknown fields and unsupported versions. Paths are data and never dereferenced. Standalone validity certifies no authorization, provider use, write or review.

## Schema and future reviewed application

Regenerate the schema with the following command and check parity with the runtime tests.

```sh
python -c 'from productbrain.proposal_contract import schema_v2; import json; print(json.dumps(schema_v2(), indent=2, ensure_ascii=False))' > contracts/graph-proposal-v2.schema.json
```

The structural checker interprets the subset emitted by the generator from the same definition. Independent Draft 2020-12 tests verify examples and structural negatives when the optional development library is present. Shape alone cannot validate relationship endpoints, workspace authorization, lineage basis, dates or evidence text. The canonical semantic helpers reject those violations separately. Future Skill packaging must link to the authoritative schema or synchronize and parity-test any distributed copy. The current Skill has no v2 behavior.

**PB-009** must map per-item v1 locators to immutable source revisions losslessly and retain exact lookup, scope isolation, schema backup and recovery, existing receipts and baselines. Preserve distinct proposal item, domain identity and immutable revision semantics. No physical schema is chosen here.

**PB-010** must bind exact content fingerprint and actual workspace revision to a server-owned preview token. A human reviews precise accepted/rejected item IDs. Local dependencies returned here describe required sources, passages, entities, predecessors, lineage and scoped references; workspace dependencies still need lookup. Verify dependency closure and workspace authority at preview and again inside one atomic apply transaction, reject stale previews and conflicting replays, and record actual committed changes in immutable receipts. Idempotency must bind the exact proposal, base revision and decision set. No approval or commit timestamps are agent-controlled. No token is issued at PB-008.

## Reviewed application follow-up

PB-010 adds a separate interactive `graph review-v2` command after migration 3. The existing v1 proposal commands, HTTP endpoints and Skill retain their semantics. [Reviewed v2 guide](REVIEWED_V2.md)
