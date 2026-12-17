# Workbench guide

Start with a [synthetic workspace](INSTALL.md#first-run).

| Page | Try |
|---|---|
| Chat | Ask why social login was deferred. Open a citation, then return to the draft. [Welcome](../assets/screenshots/chat-welcome.png) · [Active evidence](../assets/screenshots/chat.png) |
| Graph Explorer | Find social login, then inspect its neighborhood and follow an edge to evidence. [Overview](../assets/screenshots/graph.png) · [Edge evidence](../assets/screenshots/graph-evidence.png) |
| Timeline | Compare March and June, and inspect how effective and recorded scopes differ. [Decision history](../assets/screenshots/timeline.png) |
| Sources | Sort or filter the library, open a cited source and compare any stored revisions. [Source reader](../assets/screenshots/sources.png) |
| Graph Updates | Validate an agent proposal, review dependencies and accept selected changes. [Proposal review](../assets/screenshots/proposal.png) |
| Evaluation | Run the reference suite, switch metrics and compare a case. [Real benchmark view](../assets/screenshots/evaluation.png) |
| Settings | Set retrieval defaults, inspect local availability or download the Agent Skill. |

Screenshots use the actual workbench with synthetic records.

![Authorized files, external agent, validated proposal and human review](../assets/diagrams/agent-workflow.svg)


## PB-015 development workbench

Graph explorer's canonical finder supports exact IDs, normalized labels and aliases, typed revisions, scoped historical views and on-demand evidence. **Proposal v2** in Graph Updates uses explicit dependency-safe selection and review. Settings reports migration and freshness status. See the [reviewed identity and v2 workflows](IDENTITY_REVIEW.md).

Use [source update planning](SOURCE_UPDATE_PLANNING.md) from Sources to compare an authorized local snapshot with an exact revision. The plan links direct evidence and relevant canonical records. Review and apply any resulting proposal separately in Graph Updates.
