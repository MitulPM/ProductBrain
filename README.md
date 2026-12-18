# ProductBrain

Work through a product change before asking someone or an agent to build it.
Write down what a customer does, what should happen, and what must stay true.
When the evidence changes, revisit the cases it actually affects.

[Make a first decision](docs/DECISION_LAB.md) · [Install and run](docs/INSTALL.md) · [Compatibility workbench](docs/WORKBENCH.md)

## Quickstart

On the development rebuild branch, open `decision-lab/index.html` in a
browser or run `python -m productbrain serve` from the checkout and open
the local address it prints. No account or provider is needed.

Try the built-in example first. Change one condition, leave any unknown
outcome open, then download the decision so you can reopen it later.
Keep an exact source passage if you want to see what changed on a return visit.

The draft is local to the browser tab. Download the decision file to keep a
copy. You choose which cases leave the draft and can review every byte of an
outgoing packet before download. ProductBrain does not run an agent, test a
build, or approve an outcome on your behalf.

## About this branch

Decision Lab is the new development entry, not a new published release.
Existing React routes and the native workbench are still supported; launch
them explicitly with `serve --workbench` or `serve --legacy`. The published
0.0.2 package has its existing behavior. [Use or recover a legacy workspace](docs/LEGACY_RECOVERY.md).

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
