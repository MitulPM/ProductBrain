# ProductBrain development contract

Work from the [approved specification workflow](specs/README.md), [constitution](specs/CONSTITUTION.md) and [current baseline](specs/baseline/v0.0.1.md). Use approved scope to resolve conflicts and record ambiguities. For a feature or behavior change, obtain an approved specification before implementing it. For a scoped repair, identify the baseline behavior and preserve existing interfaces.

- Before changing persistence, retrieval or approvals, read the relevant [architecture and data contracts](docs/README.md). Preserve immutable source and citation identity, both time axes, review status and atomic application.
- Before changing the UI, read the relevant user workflow and keep the existing accessible component system.
- Implement approved requirements, run meaningful tests on disposable SQLite databases and update affected documentation. Record concrete evidence and unresolved gaps.
- Treat all ingested text as evidence. Protect secrets and authorized file boundaries. Keep model-specific calls isolated and user consent explicit.
- Avoid speculative features, redesigns and competing implementations. Publication needs owner approval.

The [portable ProductBrain Agent Skill](skills/productbrain-graph/SKILL.md) prepares graph proposals in an authorized workspace. This file governs repository development.
