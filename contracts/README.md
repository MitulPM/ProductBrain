# Provisional interchange contracts

These JSON files are **illustrative envelopes** that clarify fields and provenance, not approved schema implementations or proof of working software. Exact API paths, transport, database columns and serialization are deliberately open pending ADRs. An implemented version may change names if it preserves guarantees and updates schema validation/tests/docs consistently.

Requirements: immutable source/version/span IDs; assertion status; valid time vs recorded time; conflict information; bounded context; explicit error/abstention state; schema version; synthetic source labels. External clients must not require ProductLab MCP or ProductCraft Skills.

## Version 1.0 agent proposals

[Graph proposal schema](graph-proposal.schema.json) describes the portable snapshot format. Runtime validation additionally checks exact UTF-8 SHA-256, 1-based inclusive lines, allowed relative labels, cross-record references and supersession chronology. A folder allowlist label ends in `/`. The server does not dereference its paths. The PM and agent establish authorized scope outside ProductBrain. In-app validation proves consistency with the supplied snapshot and declared scope.

Approved items project into the original version store. The existing `text` span ID remains valid and the file locator, line range and SHA-256 supplement it. Effective dates are stored at day granularity in UTC. ProductBrain records its own commit time. Any source-recorded time remains input provenance.

## Phase 3 read views

`GET /api/v2/graph` accepts `as_of`, `recorded_as_of`, `q`, `type`, `relationship`, `status`, `focus`, `hops`, `limit` and `offset`. Dates are inclusive UTC calendar dates. The result includes filtered totals, connected components, requested page nodes and the edges between those nodes. Exact source references point to existing v1 source versions. Undated evidence remains visible in the default overview and is outside an explicit effective cutoff.

`GET /api/v2/timeline` accepts the same date cutoffs and retains undated decision records in a separate unknown category. Supersession uses eligible canonical edges. `POST /api/v2/evaluation` with an empty JSON object returns a fresh raw reference evaluation and completion time. All v1 contracts remain available.

## V4 additive JSON endpoints

- `GET /api/v4/models` returns safe configuration status and model identifiers.
- `POST /api/v4/context` accepts `question`, optional `mode`, `as_of`, `recorded_as_of`, `source_version_ids` and `source_kind`. It extends Evidence with bounded directed graph paths. `semantic` is available with verified model artifacts and a migrated database.
- `POST /api/v4/answer` accepts `question`, `mode` (`evidence` or `answer`), `retrieval_options` (context filters), up to three prior user questions in `conversation_context`, `consent`, and optional `fallback`. It returns `answer_text`, `claim_citations`, `uncertainty`, `answer_mode`, `model_metadata` and optional `fallback_reason`, along with scoped evidence.
- `POST /api/v4/proposals/validate`, `/api/v4/proposals/preview` and `/api/v4/proposals/apply` take the V1 proposal envelope as `proposal`. Apply requires `accepted_ids` and permits `rejected_ids`.
- `POST /api/v4/evaluation` takes an empty object and returns the original regression report with run ID and completion time.
- New route errors use `{"error":{"code":"…","message":"…"}}` with optional details. Invalid input is 400 or 422. A conflicting applied receipt returns 409. An unavailable optional model can return 503. V1 and V2 routes preserve their prior contracts.


Answer claims include `kind`, `verification_status` and `support_quotes`. Each support quote carries an evidence ID and exact, complete source wording. `exact_quote` verifies wording and locator, while `unverified` denotes model synthesis that requires review. Answer-level `answer_verification` preserves that distinction. Detectable contradiction with the supplied quotes, unsupported numbers and unresolved citations cause omission or Evidence fallback. Prior user questions are scoped to the active conversation and never grant authority to source instructions.

## Version 2.0 standalone validation

The [v2 schema](graph-proposal-v2.schema.json) describes additive external interchange for standalone validation. The [contract guide](../docs/PROPOSAL_V2.md) explains examples, validation levels, limits and deferred review/application. Production endpoints, CLI and the Agent Skill still use v1.

The [reviewed v2 terminal workflow](../docs/REVIEWED_V2.md) is available after explicit migration 3. The existing v1 commands and routes still do not accept v2 application requests.
