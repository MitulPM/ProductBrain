# Architecture decisions

| Decision | Rationale |
|---|---|
| Python and SQLite | Run the loopback API, CLI and portable transactional store without a service dependency. |
| React, TypeScript and Vite | Provide a shared seven-page workbench and bundle it into the Python distribution. |
| Explicit temporal scopes | Keep effective and recorded time separate so revisions and historical retrieval remain interpretable. |
| Local Evidence and optional Answer | Keep retrieval usable offline and isolate consent-based generation from evidence and persistence. |
| Agent proposals and manual approval | Let external agents prepare candidate knowledge from authorized files. Validate and approve it before applying an atomic store update. |

See [application architecture](V5_ARCHITECTURE.md) and the [development constitution](../specs/CONSTITUTION.md). Revisit a decision through an approved specification.
