![ProductBrain v0.0.2. Product knowledge, connected.](assets/branding/productbrain-hero.png)

ProductBrain is a local-first knowledge workbench for product managers and the agents that help them. It connects decisions, assumptions, evidence and history through structured records, temporal retrieval and human-reviewed agent proposals.

[Quickstart](#quickstart) · [Workbench](#workbench) · [Agent workflows](#agent-workflows) · [Documentation](docs/README.md)

## Why ProductBrain?

Product decisions accumulate across research notes, specs, experiment readouts and conversations. An agent can read those documents, but keeping identities, evidence and historical context consistent takes deliberate work. ProductBrain gives teams a place to preserve and inspect that knowledge, and to review proposed changes before they become part of the record.

The project is developing toward product knowledge, decision and prioritization intelligence. Whether this approach is more useful than a well-maintained Markdown workflow remains an open evaluation question.

## Quickstart

On the development rebuild branch, `productbrain serve` opens the
[Decision Lab](decision-lab/README.md). The earlier React workbench remains
available at `/chat` and through `serve --workbench`; `serve --legacy`
opens the native workbench. The install example below is for the existing
published 0.0.2 release, not the rebuild branch.

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install https://github.com/MitulPM/ProductBrain/releases/download/v0.0.2/productbrain-0.0.2-py3-none-any.whl
productbrain --version
productbrain --db productbrain-demo.sqlite3 seed
productbrain --db productbrain-demo.sqlite3 update
productbrain --db productbrain-demo.sqlite3 serve
```

Open [Chat](http://127.0.0.1:8000/chat) and ask “Why did we deprioritize social login in March?” Inspect an exact citation or compare March and June in Timeline. The seeded workspace is synthetic. See [installation](docs/INSTALL.md) for pip, source distributions, optional MiniLM and safe upgrades.

## Workbench

![Local Evidence chat showing an exact source citation](assets/screenshots/chat.png)

- **Chat and Sources** retrieve evidence and open immutable source versions and exact passages.
- **Graph and Timeline** explore stored relationships and compare recorded decision history.
- **Graph Updates** reviews and selectively applies v1 proposals. **Evaluation** runs the reference benchmark.
- **Evidence** runs locally. **Answer** uses an optional provider after explicit consent. [Provider setup](docs/ANSWER_PROVIDER.md)

## Agent workflows

The bundled [Agent Skill](skills/productbrain-graph/SKILL.md) guides an agent through authorized Markdown and text, exact source snippets and a v1 proposal that stops at human review. Follow the [installation and review guide](docs/AGENT_INTEGRATION.md).

For richer knowledge, use the [v2 schema](contracts/graph-proposal-v2.schema.json), [standalone validation](docs/PROPOSAL_V2.md) and [interactive terminal walkthrough](docs/CANONICAL_FOUNDATIONS.md). The browser, HTTP proposal routes and bundled Skill continue to use v1.

## What’s new in v0.0.2

- A canonical vocabulary of 27 knowledge types and 14 directed predicates, with typed attributes, applicability, temporal semantics and exact evidence references.
- Recoverable SQLite migrations that preserve legacy citations and add a product-scoped projection and durable native v2 records.
- Interactive review that binds exact proposal bytes and workspace state, checks item dependencies at apply time and records an immutable receipt.

![Local architecture showing distinct legacy browsing and reviewed native v2 persistence](assets/diagrams/architecture.svg)

[Architecture](ARCHITECTURE.md) · [Knowledge model](KNOWLEDGE_MODEL.md) · [Migration and recovery](docs/KNOWLEDGE_PROJECTION.md) · [Release notes](docs/RELEASE_NOTES.md)

## Evaluation and limitations

The original synthetic retrieval benchmark reproduces its stable measures on both original and migrated workspaces. The fictional Relay corpus supplies longer-running cases for future evaluation. Neither establishes performance on real product data or comparative PM benefit. [Evaluation and reproducibility](docs/EVALUATION.md) · [Datasets](docs/DATASET.md)

Native v2 knowledge can be applied through the terminal; browser retrieval still reads legacy records. Production decision tracing, prioritization, v2 HTTP/Skill integration and representative-scale performance remain outside this release. [Full limitations](docs/LIMITATIONS.md)

## Documentation and contributions

Start with the [documentation index](docs/README.md), [CLI](docs/CLI.md) or [API](docs/API.md). Contributions follow the [specification workflow](specs/README.md) and [contribution guide](CONTRIBUTING.md). See [security](SECURITY.md) for the local trust boundary and reporting path.

Licensed under [Apache-2.0](LICENSE). See [third-party attribution](docs/V5_SECURITY_AND_ATTRIBUTION.md).
