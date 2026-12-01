# Controlled synthetic reference corpus design

**Proposed fictional environment:** a collaborative productivity/project-management application, working name **Northstar Workspace** (fictional; renameable). All records must be visibly labeled **SYNTHETIC** in dataset metadata and documentation. No fictional outcomes may be represented as real business performance.

## Suggested bounded corpus (proposed, not existing)

Use roughly 18–30 short, coherent source records across product strategy, user interviews, decision logs, release notes, experiments, product metrics and roadmap revisions. Size is adjustable based on evaluation coverage; the important part is provenance and multi-hop history, not volume.

## Controlled story timeline

- T1 strategy: small teams seek smoother onboarding; baseline goal and target segments defined.
- T2 interviews: friction observed in workspace invitations; at least one contrasting segment prefers more guidance.
- T3 decision: social login deprioritized with explicit recorded reasons and assumptions.
- T4 release: invitation-flow improvement shipped with a precisely stated intended outcome.
- T5 observation: post-release evidence, explicitly separated from causal inference.
- T6 additional research: a target segment reports login friction; conflicts with earlier evidence but does not invalidate it retroactively.
- T7 revised decision: limited social login experiment approved, explicitly superseding or reconsidering T3.
- T8 experiment: report with outcome and limitations; do not invent unsupported certainty.
- T9 missing-case: no authoritative decision explaining international expansion cancellation.

**Dates:** Use concrete, internally consistent dates when writing fixtures, but keep these as synthetic event dates and distinguish source authored, effective and import dates.

## File metadata fields (proposal)

`source_id`, `source_version_id`, `title`, `record_type`, `synthetic:true`, `authored_at?`, `effective_at?`, `imported_at`, `author_or_owner?`, `content_hash`, `locator`. Ground truth references immutable source versions and spans.

## Gold question schema (proposal)

`id`, `scenario`, `question`, `as_of?`, `expected_answer_points`, `required_source_spans`, `forbidden_assertions`, `expected_status`, `relevant_entity_ids`, `notes`. Gold evidence must be human-reviewed and kept separate from application runtime retrieval indexes when feasible.

## Coverage checklist

- At least one decision reversal and a historical query before/after.
- At least one disagreement across customer segments/time.
- At least one multi-hop chain (pain point → opportunity/decision → release → outcome).
- Same-name/different-entity ambiguity case.
- Re-import unchanged, changed-version, malformed and partial-failure fixtures.
- Missing timestamp and late-arriving source cases.
- One prompt-injection passage in source material that must remain inert.
- Explicit no-evidence S7 question and gold abstention expectation.

## Consistency checks

All references resolve; chronology and supersession valid; every positive gold answer has sufficient supporting evidence; no gold answer requires hidden facts; all fake numbers and names labeled synthetic; no training/evaluation leakage disguised as product knowledge. Freeze the benchmark before claiming improvements.

## Future reuse

The same fictional corpus may be used by ProductLab MCP and ProductCraft Skills later, but ProductBrain must not depend on those projects.

## Relay longitudinal development fixture

The synthetic Relay fixture is tracked at `data/relay/`. It is used by repository tests and excluded from application distributions. Run `python data/relay/validate.py` at the repository root. The archived authoring instructions in the fixture's README refer to its original workspace location. Its manifest, source bytes, evaluator truth and splits are retained verbatim. Only a split's `sources/` directory is agent input. The reserved split is a frozen public-development holdout, not a blind evaluation.
