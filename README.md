# ProductBrain

**Stop writing the same brief for every agent.**

You settled the access rules last week. Today the ticket says “simplify guest access,” and you’re back in Slack looking for the exception you promised a customer. A new agent joins the project tomorrow. The brief starts over.

ProductBrain keeps the decisions you’ve approved with the sources that explain them. Give an agent the rules that apply to its job. When it brings back a build, you have something concrete to check it against.

[See a change through](#follow-one-change) · [Integrations](#integrations) · [Installation](#installation)

<img src="assets/readme/cover.jpg" alt="ProductBrain: Ship the change. Keep the promise. A violet glass notebook with a small prism reflection." width="1280" height="640">

> **In development.** The illustrations show the planned workflow with a fictional example. There’s no new desktop installer or agent integration yet.

## Follow one change

**Let guests comment on a report.** Easy to write on a ticket. Before anyone opens the editor, you still need to answer: Which guests? What about people you already invited? Could a comment affect the bill?

<img src="assets/readme/product-map.svg" alt="ProductBrain workflow: keep a decision with its source, pass the relevant parts to an agent, and attach build evidence to the decision." width="1200" height="525">

### Give the agent the decision

Newly accepted guests can comment. Paid editors keep editing. The agent should leave earlier invitations alone until you make that call. The brief carries those specifics and links back to the rule, so you can check the wording without digging through the chat.

<img src="assets/readme/agent-brief.svg" alt="Example brief: newly accepted guests can comment, paid editors keep editing, and comments cannot add a seat. Earlier invitations remain unresolved." width="1200" height="532">

### Check the behavior that’s easy to miss

The comment appears in the test. The paid-seat count goes from 10 to 11. That’s the change you never asked for.

<img src="assets/readme/product-diff.svg" alt="Fictional build: guest comments appear as intended, but billing shows 11 seats where 10 were expected." width="1200" height="524">

A passing check from yesterday’s build can’t answer for today’s. If nobody checked today’s seat count, leave it open. Keep the result next to the decision so the next agent can pick up where this one stopped.

<img src="assets/readme/evidence-trail.svg" alt="The check links to the exact approved source and evidence from the build under review." width="1200" height="532">

## Integrations

<img src="assets/readme/integrations.svg" alt="Codex is the first planned integration, followed by Claude Code. Both are intended to use scoped CLI and MCP access to the local service." width="1200" height="530">

**Codex first, then Claude Code.** The agent can ask for context where it already works, or you can start from a decision in ProductBrain and choose what to share. CLI and MCP are planned. The owner decides what the agent can read and which suggestions become product knowledge.

## Installation

**The new desktop app isn’t available yet.** The [historical releases](https://github.com/MitulPM/ProductBrain/releases) are earlier prototypes and don’t have the workflow above.

## Is a dated note enough?

Often, yes. Use one if people can find the current rule and agree on what proves it worked. ProductBrain is for the change you revisit a month later, after the rule has moved and the original agent is gone. We’re testing whether it saves review work compared with keeping a good note.

<details>
<summary>See how the local architecture is planned</summary>

<br>

<img src="assets/architecture.svg" alt="The proposed desktop app and agent gateway share a local service that checks scope and updates a local record." width="1080" height="420">

The app and the agent tools share a local service. It checks the scope before reading evidence or writing the decision record. [Read the architecture](docs/architecture.md).

</details>

[Security](SECURITY.md) · [Apache‑2.0](LICENSE)
