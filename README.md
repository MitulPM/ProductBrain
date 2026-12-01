![ProductBrain v0.0.1. Product knowledge, connected.](assets/branding/productbrain-hero.png)

ProductBrain is a local-first workbench for product decisions, the evidence behind them, and how they change over time. Ask a question, inspect the exact cited passage, or follow a relationship back to the decision it supports.

[Quickstart](#quickstart) · [Workbench](#workbench) · [Agent Skill](#agent-skill) · [Documentation](docs/README.md)

## Quickstart

Use Python 3.11 or later for the base application. From a directory containing the verified release wheel, create an isolated install:

```sh
uv tool install ./productbrain-0.0.1-py3-none-any.whl
productbrain --version
productbrain --db productbrain-demo.sqlite3 seed
productbrain --db productbrain-demo.sqlite3 update
productbrain --db productbrain-demo.sqlite3 serve
```

Open [Chat](http://127.0.0.1:8000/chat) and ask “Why did we deprioritize social login in March?” Open a citation to inspect the stored excerpt, or compare the March and June decisions in Timeline. These commands use a synthetic corpus. The wheel is a local release artifact; see [installation](docs/INSTALL.md) for pip, source builds and model provisioning.

## Development milestone

The v0.0.2 candidate adds typed knowledge, exact v2 proposal validation, and transactional terminal review. Existing web workflows continue to use v1. The [milestone walkthrough](docs/CANONICAL_FOUNDATIONS.md) demonstrates the supported workflow and recovery on a disposable workload.

## Workbench

![Local Evidence chat with an exact quote and source citation](assets/screenshots/chat.png)

- **Chat and Sources** retrieve exact evidence and let you inspect immutable versions and compare revisions.
- **Graph Explorer and Timeline** show relationships, provenance and changes across effective and recorded time.
- **Graph Updates** validates proposals and records explicit human approvals and replay receipts.
- **Evaluation and Settings** compare retrieval methods on the reference corpus and configure local preferences.

[See all seven workflows](docs/WORKBENCH.md).

## How it works

The React frontend and CLI use the same Python application and SQLite store. Keyword, concept-vector, graph and temporal graph retrieval run locally. Optional MiniLM embeddings run locally after provisioning. **Evidence** is extractive and works without a model provider. **Answer** requires a configured provider and explicit consent for each external request. [Architecture](docs/V5_ARCHITECTURE.md) · [Answer setup](docs/ANSWER_PROVIDER.md)

## Agent Skill

Ask a compatible external agent to read explicitly authorized Markdown or text and prepare a validated proposal. ProductBrain verifies snapshots and exact lines. A human chooses what to apply. [Install and use the skill](docs/AGENT_INTEGRATION.md).

## Evaluation and limitations

The synthetic reference benchmark measures retrieval and citation checks, not generated answer quality. Run `productbrain evaluate` to reproduce it. Live Answer quality, independent UX and graph readability, physical-device and screen-reader checks remain unverified. [Measurements](docs/EVALUATION.md) · [Limitations](docs/LIMITATIONS.md)

## Development and license

See [Contributing](CONTRIBUTING.md), [specifications](specs/README.md), [Security](SECURITY.md) and the [changelog](CHANGELOG.md). ProductBrain is licensed under [Apache 2.0](LICENSE). Third-party components retain their respective terms. [Attribution](docs/V5_SECURITY_AND_ATTRIBUTION.md)
