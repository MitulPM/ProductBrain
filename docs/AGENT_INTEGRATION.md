# Agent integration

Install ProductBrain first and check `productbrain --version`. Use the [ProductBrain Graph Skill](../skills/productbrain-graph/SKILL.md) with an Agent Skills-compatible host. Copy the entire `skills/productbrain-graph` directory, including its references, into the host's skill directory, or run the [Skills CLI](https://github.com/vercel-labs/skills) against a local checkout:

```sh
npx skills add . --list
npx skills add . --skill productbrain-graph
```

Run these from the checkout root. Host-specific installation and reload may vary. To install directly from GitHub, run:

```sh
npx skills add MitulPM/ProductBrain --skill productbrain-graph
```

Example prompt: “Inspect the Markdown files in the authorized `data/v5-skill-demo/` folder. Prepare and validate a graph proposal for the demo workspace. Report the proposal path and evidence questions. Do not apply it.”

```sh
productbrain graph validate proposal.json
productbrain --db productbrain-demo.sqlite3 graph preview proposal.json
```

Open Graph Updates and review the proposal. The human selects what to approve. Keep snapshots and proofs local unless the owner explicitly authorizes disclosure. [Exact contract](../skills/productbrain-graph/references/graph-proposal.schema.json)

The bundled production Skill remains v1 and stops at review. The development v2 schema and standalone validation can prepare richer proposals. A local operator reviews and applies exact selections in the terminal. Graph Updates and HTTP remain v1. [Reviewed v2 workflow](REVIEWED_V2.md)
