<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
  <img alt="ProductBrain concept: a guest comment should leave seats at ten, but the example build reports eleven." src="assets/hero-light.svg" width="1600" height="600">
</picture>

# ProductBrain

**Give AI agents the product understanding they need to build the right thing, preserve what matters, and verify what changed.**

A guest leaves a comment. The UI looks right. But the build added a paid seat. The problem isn’t that the agent couldn’t write the code. It didn’t know which behavior had to stay true, and nobody checked the bill.

ProductBrain is a local-first product context and verification system in development for hands-on PMs and founders who build with coding agents.

> **Development status:** This is the foundation for a new production generation. There is no new app, agent plugin, or installer to try yet. [Historical releases](https://github.com/MitulPM/ProductBrain/releases) remain available and are a separate generation. All visuals here are concepts, not screenshots or measured results.

[How it should work](#how-it-should-work) · [Architecture](docs/architecture.md) · [Releases](https://github.com/MitulPM/ProductBrain/releases) · [Contribute](CONTRIBUTING.md)

## How it should work

| At the point of change | The agent needs to know |
| --- | --- |
| **What changes?** | Newly accepted guests may comment. |
| **What stays true?** | Existing paid editors can still edit; commenting must not allocate a seat. |
| **What is unsettled?** | Earlier invitations remain undecided, not implicitly approved or denied. |
| **What actually happened?** | The example build let a guest comment but increased the seat count from 10 to 11. |

A dated Markdown note is often enough. The harder case is when a decision changes, an older rule still applies to one group, and a green test does not check the side effect. ProductBrain aims to carry that context forward with exact evidence, a scope the owner can inspect, and proof tied to the build. Whether that saves work over a good note remains to be tested.

Start in a coding agent with context you’ve allowed, or start in ProductBrain and inspect a proposed change before handing it off. Both paths are intended to return to the same decision record. The owner, not the agent, authorizes changes to accepted product knowledge.

<details>
<summary>See the two entry points and the proposed knowledge path</summary>

![Concept flow: the agent or owner starts, scope is reviewed, and both paths return to one decision record.](assets/agent-workflow.svg)

![Concept evidence path: applicable cohort, guest comment rule, and a build-specific seat ledger.](assets/knowledge.svg)

</details>

## Work on the foundation

From a clean checkout, with Python 3.11 or later:

```sh
python -m unittest discover -s tests -v
python scripts/check_repository.py
```

These check the repository, not an installed application. See [development](docs/development.md) for branch conventions, [visual identity](docs/visual-identity.md) for the artwork, and [security](SECURITY.md) for reporting private issues.

[Apache-2.0](LICENSE)
