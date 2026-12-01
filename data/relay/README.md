# Relay longitudinal reference scenario · relay-1.0.0

Relay is a fictional B2B SaaS startup selling collaborative approval workflows. All artifacts, incidents, customers, interviews and measurements are synthetic. The authoring sources were the PB-002 brief and invented product facts. No private documents, customer data or user database were used.

## Corpus and periods

| Split | Source folder | Artifacts | Window |
| --- | --- | ---: | --- |
| Development | `development/sources/` | 84 | January 2024–September 2025 |
| Frozen holdout | `holdout/sources/` | 24 | October 2024–February 2025, plus earlier events learned later |

Each artifact is ordinary Markdown with an immutable scenario artifact ID. The [chronology](CHRONOLOGY.md) is orientation for reviewers. [CATALOG.json](CATALOG.json) maps artifact IDs to relative files, logical sources, revisions, effective dates and fictional arrival dates. Its `recorded` field is when the PM could know the artifact under the scenario, distinct from when any real SQLite workspace ingests it. The holdout is a parallel workstream on connector outage recovery. Evaluate it independently with its own documents.

## Evaluation use

- Development agents receive `development/sources/`. Keep the reserved source folder out of implementation and prompt tuning. An evaluator may stage the reserved source folder when the system and rubric are frozen.
- Each split's `truth/ledger.json` holds intended canonical identities, aliases, directed scoped relationships, cutoff assertions and adjudication. Each `evaluation/cases.json` holds task prompts and answer keys. Stage only the case ID, objective and cutoff fields in system prompts. Exclude truth, quotes selected by evaluators, acceptable and forbidden statements, and gold uncertainty labels from every evaluated system.
- For chronological runs, stage only the selected split's source artifacts that meet the requested effective and fictional arrival cutoffs. Give all systems the same cutoff eligibility and revision availability. The evaluator can construct this staging set from the catalog and retain older eligible versions. Missing dates stay unknown. Do not rewrite ProductBrain transaction time to emulate historical availability. PB-002 provides fixture expectations for those future tests.
- Exact evidence pointers use a relative path and a one-based inclusive single line. The expected relationships name direction explicitly. A fixture relationship illustrates the intended scenario meaning and does not authorize a production predicate or schema change. Ambiguity and uncertain inferences are part of the answer key.
- This is a frozen **public-development holdout**. Anyone with the repository can read it. Separation gives reproducible staging and makes accidental inclusion testable; it does not establish blind evaluation. A later blind study needs unseen sources and gold held separately by an evaluator. Keep this version and manifest intact. Label any later correction as a new fixture version with a change record.

## Fair Markdown comparison

Use identical authorized source bytes, prompt scope, model/version, time, evidence budget and access across all arms. A uses ordinary Markdown with normal file/search tools. B can build a navigable knowledge index, conventions, revision history and agent guidance. C can construct and review a ProductBrain graph from the same documents. None gets the evaluator annotations. A and B may make their own indexes and labels from the same inputs. Track setup, graph or index construction, updates, human review, tool calls, context, retrieval evidence, scope errors and corrections. Score required evidence coverage, correct chronology and direction, scope, uncertainty, and forbidden claims. Exact prose matching is unnecessary. Freeze protocols and success criteria before running a comparison. This checkpoint provides source and adjudication material.

## Reproduce

From the repository root, run `python specs/proposed/productbrain-v0.1.0/reference/relay/validate.py`. The standard library utility validates an immutable checkout or a copied fixture root. Use `--print-manifest` to reproduce the sorted SHA-256 inventory byte-for-byte. Source artifacts are checked in as the fixture source of truth. No generator, database, or network is required to rebuild the fixture directory from those bytes. The existing wheel fixture allowlist is unchanged and does not include this specification directory.
