# Workbench architecture

```mermaid
flowchart LR
  Agent[Authorized external agent] --> Draft[Proposal with snapshots and exact spans]
  Draft --> Review[Validate and review]
  Review --> Store[(SQLite versions and receipts)]
  CLI[Python CLI] --> Store
  Store --> Retrieval[Keyword, concept, learned and temporal graph retrieval]
  UI[React workbench] --> API[Loopback HTTP v1, v2 and v4]
  API --> Review
  API --> Retrieval
  API --> Store
  Retrieval --> Answer[Evidence or consent-gated Answer]
  Answer --> API
```

The existing Python services own identity, temporal filtering, proposal replay and source writes. Vite builds a route-split client. The Python package serves the build at the established product routes and the hashed files at `/ui/assets/`. The native compatibility interface remains at `/legacy` and through `serve --legacy`. A separate Vite dev server proxies API requests to a local backend at port 8000.

```mermaid
flowchart LR
  V1[March decision] --> Effective[Effective cutoff selects dated evidence]
  V2[June supersession] --> Effective
  R[Version import times] --> Recorded[Recorded cutoff selects what was known]
  V1 --> Recorded
  V2 --> Recorded
  Effective --> View[Historical context with immutable citations]
  Recorded --> View
```

Effective time places the source assertion on the product timeline. Recorded time limits which versions the repository knew about. Earlier source versions remain addressable after supersession. The browser owns only presentation state, URL filters and optional local chat history.

See [decisions](DECISIONS.md), [API contracts](../contracts/README.md) and [installation](INSTALL.md).

![React and CLI boundaries, Python services, SQLite and the evidence pipeline](../assets/diagrams/architecture.svg)
