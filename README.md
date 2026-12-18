<img src="assets/readme/cover.jpg" alt="ProductBrain: Ship the change. Keep the promise. A violet glass notebook with a small prism reflection." width="1280" height="640">

# ProductBrain

**Your coding agent can read the repo. It still needs to know what must not break.**

ProductBrain is a local-first project for product managers and founders who build with coding agents. Its goal is to give the agent the right product decisions and customer evidence before it writes code, then check what the build actually changed.

[See the example](#one-comment-one-extra-seat) · [How it should work](#start-in-your-agent-or-in-productbrain) · [Architecture](docs/architecture.md) · [Contribute](CONTRIBUTING.md)

> **Status:** The production app is in development. There is no new installer or agent integration to try yet. The graphics below show the intended workflow using fictional data, not a running product or measured results. [Earlier releases](https://github.com/MitulPM/ProductBrain/releases) belong to a different generation.

## One comment. One extra seat.

You ask an agent to let guests comment on a report. Its test confirms that a comment appears. Nobody checked billing, so a customer gets charged for an extra seat. The agent got the feature right and the product behavior wrong.

<img src="assets/readme/product-diff.svg" alt="Fictional comparison: new guests can comment, paid editors retain access, and earlier invitations are unresolved. Expected 10 paid seats; the tested build had 11." width="1200" height="524">

The proposal affects newly accepted guests. Paid editors keep their access, and comments must not create a paid seat. Earlier invitations remain unresolved. That distinction should reach the agent **before** it writes the implementation or its acceptance tests.

## Start in your agent or in ProductBrain

<img src="assets/readme/two-entrances.svg" alt="A coding agent can ask for authorized context; a product owner can review a change in ProductBrain and then hand it to an agent. Both planned paths return to the same decision record." width="1200" height="552">

1. **Before code:** Give the agent the current approved rule, affected customers, and the behavior it must preserve.
2. **When judgment is needed:** Review the proposed change next to its source. The owner decides what becomes product knowledge.
3. **After code:** Compare what the build did against what you approved. Keep the result with the decision.

## Evidence should survive the handoff

<img src="assets/readme/evidence-trail.svg" alt="Keep the approved revision and the exact passage. Build A’s passing seat check does not prove Build B passed." width="1200" height="532">

A dated note can be enough. It gets harder when a newer rule affects one cohort, an older rule still protects another, and a later build changes how both behave. ProductBrain aims to keep those details together so a PM can verify them without reconstructing the conversation. **If no matching evidence shows that billing passed, the answer is unknown, not green.**

<details>
<summary>Look inside the proposed architecture</summary>

<br>

<img src="assets/architecture.svg" alt="Proposed architecture: the desktop and agent gateway call a local service that checks scope and writes to a local record." width="1080" height="420">

The local service owns authority and writes. The agent receives only the context it is allowed to see. Evidence and a build-specific result remain distinct from owner approval. [Read the architecture](docs/architecture.md).

</details>

## Work on the foundation

This repository currently contains the design, architecture, and engineering checks for the new generation. If you’re contributing, start with the [development guide](docs/development.md):

```sh
python -m unittest discover -s tests -v
python scripts/check_repository.py
```

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE)
