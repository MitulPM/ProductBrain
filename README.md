# ProductBrain

**You asked for guest comments. The agent added a paid seat.**

The test passed. A guest could comment. Billing still went from 10 seats to 11, because the person who wrote the task never copied over the rule that commenting must never add a seat.

ProductBrain is for PMs and founders who hand work to coding agents. We’re building it to carry the product decision into the work: who the change applies to, which customer promises still hold, and what to check before you call it done.

[See the workflow](#from-product-decision-to-build-evidence) · [Integrations](#integrations) · [Installation](#installation) · [Architecture](docs/architecture.md)

<img src="assets/readme/cover.jpg" alt="ProductBrain: Ship the change. Keep the promise. A violet glass notebook with a small prism reflection." width="1280" height="640">

> **In development.** The example is fictional. The new desktop app and agent integrations are not available to install yet.

## From product decision to build evidence

<img src="assets/readme/product-map.svg" alt="Overview: keep the approved decision and its source, send only the relevant cases to an agent, and compare the actual build to the approved rule." width="1200" height="525">

Write down a rule where you can find it again. When an agent picks up a related change, give it the approved version with the source attached. After the build, bring the evidence back to that same decision. If billing was never checked, billing stays unknown.

## What the agent gets

For the guest-comment change, a useful brief tells the agent which guests qualify and which cases need a separate decision. The agent can start in its own tool, or you can review the brief in ProductBrain before handing it off.

<img src="assets/readme/agent-brief.svg" alt="Example handoff: newly accepted guests can comment; existing editors keep access; no extra seat; earlier invitations unresolved; check the current build's seat count." width="1200" height="532">

The owner approves changes to the product record. Only selected fields go into an agent handoff.

## See what changed

<img src="assets/readme/product-diff.svg" alt="Fictional Product Diff: 10 seats expected, 11 observed after the guest comment. Earlier invitations are unresolved." width="1200" height="524">

Open the passage behind the rule, then open the evidence from the build you’re reviewing. A passing seat check from a previous build cannot clear this one.

<img src="assets/readme/evidence-trail.svg" alt="Follow the approved revision to its exact passage, then check evidence from the same build." width="1200" height="532">

## Integrations

<img src="assets/readme/integrations.svg" alt="Codex is the first planned integration, Claude Code the second. Both are intended to use a scoped local CLI and MCP interface." width="1200" height="530">

We’re building for **Codex first**, then **Claude Code**. The planned CLI and MCP interfaces give each agent a way to read the product context you allow. You’ll also be able to start from a decision in ProductBrain and choose what to pass to an agent. Neither integration ships in this generation today.

## Installation

**The new app isn’t available to install yet.** We’re working toward an offline desktop build. There’s no setup command or model key to enter for the new generation today.

[View historical releases](https://github.com/MitulPM/ProductBrain/releases) if you need the earlier prototype. Those packages do not include the workflow shown here.

## When a note is enough

Keep using a dated note if the decision is easy to find and a quick check settles it. ProductBrain is for the next change, when a rule has been revised, an exception still applies, and the agent needs to know which build was actually checked. We’re testing whether keeping that record saves review work compared with a well-maintained note.

<details>
<summary>How the local architecture is planned</summary>

<br>

<img src="assets/architecture.svg" alt="Proposed architecture: the desktop and agent gateway call a local service that checks scope and writes to a local record." width="1080" height="420">

The desktop and agent tools use the same local service. The service checks scope before reading evidence or writing product knowledge. [Read the architecture](docs/architecture.md).

</details>

[Security](SECURITY.md) · [Apache‑2.0](LICENSE)
