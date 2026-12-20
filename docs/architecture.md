# Architecture

This page describes the target architecture. The development source includes the native desktop shell, a React workspace and a Python service with local SQLite stores. Only the scoped behaviors listed in the candidate’s verification evidence are qualified. Internal Linux runs with disposable fixtures do not establish ordinary product-graph coverage, live connector access, or a public installer.

![Proposed architecture: interfaces call the local application service, which owns authority and durable records.](../assets/architecture.svg)

| Boundary | Intended owner | Rule |
| --- | --- | --- |
| Desktop lifecycle | Tauri 2 shell with narrowly scoped Rust commands | Native dialogs and processes; no policy decisions, broad shell surface or direct database writes. |
| Frontend | React and TypeScript, built with Vite | Home, Product and Evidence; an authored accessible view is always available. |
| Design system | Owned Paper & Iris components using scoped primitives | Canonical facts and decisions do not change when their presentation changes. |
| Application engine | Python | Validates product scope, baselines, authority and acceptance; owns atomic writes and receipts. |
| Storage | SQLite | Immutable source revisions; indexes and projections are rebuildable. |
| Knowledge and retrieval | Engine-owned context assembly | Scope first, rank second. Preserve exact citations; similarity is not authority. |
| Agent gateway and skill | CLI and MCP adapters plus one discoverable skill | Both entry points use the same service and scope. No assumption that MCP can launch an agent. |
| Connectors | Explicit, revocable adapters | Import observations, never approve a policy. No provider connection by default. |
| Contracts | Narrow, versioned types shared at process boundaries | Declarative UI and imported text never grant access. |
| Verification | Disposable, build-specific observations and regression tests | An outcome is unknown when the check does not cover it. |
| Distribution | Platform packaging built after installed tests | Versioned artifacts, notices, checksums, recovery and explicit release approval. |

Do not infer that every boundary in the diagram has a complete ordinary user route. Keep development builds separate from released artifacts and verify installed behavior on the exact candidate before making availability claims.

## Product Diff

![Concept Product Diff showing a changed guest outcome, protected seat behavior and an unresolved earlier-invitation case.](../assets/product-diff.svg)

The comparison should answer three questions in plain language: what changed for whom, what still holds, and what supporting evidence actually proves it.
