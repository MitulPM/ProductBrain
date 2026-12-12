# Reviewed identity actions

PB-015 adds non-destructive identity review to the development workbench. Open **Graph explorer → Find canonical knowledge**, choose a product and select an original record. Use **Review new alias** or **Compare and reconcile**. The comparison presents the original records and a bounded sample of revisions, cited evidence, and detected attribute differences. Choose a representative explicitly. That choice provides a single-hop navigation association and leaves the original knowledge intact.

Existing relationship endpoints, revision IDs, source citations, typed attributes, and proposal receipts remain addressable. The preview samples claims and relations only through the selected evidence, with an explicit incomplete impact note. It does not enumerate every incident edge. A sampled edge joining the pair can be marked as a possible resolved-view self-loop. Original edge direction and scope remain intact.

Use the association or alias history to review a withdrawal. The earlier action and its receipt remain available at historical recorded cutoffs. Correct a mistaken association by withdrawing it and separately reviewing the replacement. Cancelling a preview or leaving an identity undecided makes no durable identity decision. Conflicting or chained assignments and incomplete association histories prevent additional reconciliation until a complete decision can be established. A withdrawal by exact action ID remains available.

## Storage and review

Explicit migration 5 creates the append-only `identity_review_actions` table and two product/role/time indexes. Existing migration-4 alias assertions remain authoritative. Derived label keys may be rebuilt without creating any identity decisions. The SQL migration payloads for versions 1–4 retain their original checksums.

The review transaction verifies an exact digest, workspace, incarnation, generation, same-product targets and evidence, and representative constraints. Alias write, key synchronization, action, immutable receipt, and generation advance commit together. Replay of exact bytes returns the existing receipt. Reset refuses a workspace with accepted identity actions. Restore a verified backup to a fresh path. Restoring a committed backup preserves receipts while invalidating outstanding previews. Restore to a pre-migration backup for schema rollback and retain the newer file to preserve later decisions.

The terminal uses the same operations:

```sh
productbrain --db workspace.sqlite3 migrate --backup workspace.before-identity.sqlite3
productbrain --db workspace.sqlite3 graph review-identity identity-action.json
productbrain --db workspace.sqlite3 graph receipt-identity identity-action.json
```

A single `identity-review/1` file contains `version`, `operation_id`, `kind`, `product_id`, `identity_id`, and `rationale`. `add_alias` also takes original `label` and `origin` (`reviewed_assertion` or `source_explicit`). Source-explicit origin requires a scoped exact `evidence_id`. An alias can carry an optional `effective` interval with precision, start and end. `reconcile` takes `representative_id`. `withdraw_alias` and `withdraw_equivalence` take `reverses`, the original operation ID. An exact scoped `evidence_id` is otherwise optional. Save exact action bytes to recover a browser-issued receipt later.

## Browser authorization boundary

Graph Updates accepts a v2 JSON file in **Proposal v2** while keeping the existing v1 intake. It validates exact bytes, previews workspace-dependent changes, and requires selection of every dependency for each accepted item. Reviewed proof includes the target product and workspace generation. Identity changes use the same browser review steps. Preparation binds explicit accepted and rejected selections to stored exact bytes, an expiring preview, and a one-time challenge. Type the displayed confirmation phrase to submit the exact prepared approval. Cancellation drops the capability. A generation change requires a new preview. Receipt recovery verifies original bytes and, for v2, the original exact selection.

The separate loopback adapter requires the same local origin, browser Fetch Metadata, a workbench-specific header and a signed HttpOnly SameSite=Strict cookie. It rejects generic approval flags, cross-cookie handles, substituted payloads, stale workspace authority and unexpected request fields. The browser and terminal invoke the same transaction services. This is an explicit local review boundary, not authenticated human identity. A process with equivalent local OS access can automate a browser or a terminal. Treat such processes as trusted within this operating model. Do not expose the workbench as a remote review service.

## Capability audit and workbench integration

| Checkpoint | Function verified in the implementation | Workbench access |
| --- | --- | --- |
| PB-001 | Reproducible original retrieval and exact citations | Legacy Chat, Graph, Timeline, Sources and Evaluation remain available |
| PB-002 | Synthetic Relay development corpus | Development fixture through documented import and evaluation workflows |
| PB-003 | Canonical type and predicate registry | Canonical search type restriction, revision type and v2 reviewed relations |
| PB-004 | Typed fields and applicability | Graph canonical revision detail and Graph Updates proposed fields |
| PB-005 | Relationship direction and interpretation | Existing graph edges and bounded reviewed evidence-linked examples |
| PB-006 | Effective interval, recorded time and eligibility | Timeline legacy dates and canonical history dialog with explicit date context |
| PB-007 | Exact immutable passages, source versions and lineage | Graph evidence detail and on-demand canonical Sources view |
| PB-008 | Standalone v2 validation | Graph Updates, Proposal v2 diagnostics |
| PB-009 | Explicit migration, backups and projection freshness | Settings workspace status and terminal recovery guidance |
| PB-010 | Reviewed native v2 apply and immutable receipts | Graph Updates preview, dependencies, accepted/rejected selection and receipt recovery |
| PB-011 | Verified v0.0.2 packaging and compatibility | Existing seven pages retained; no change to published release identity |
| PB-012 | Reproducible scale workloads | Evaluation links the separate scale benchmark report |
| PB-013 | Scoped exact identity, bounded revisions and evidence | Graph finder, original record detail and on-demand citation pages |
| PB-014 | Scoped label, historical and alias candidates | Graph finder, with light discovery entry points in Chat and Timeline |
| PB-015 | Reviewed alias, association and append-only withdrawal | Contextual Graph decisions and receipt recovery in Graph Updates |

The additions reuse the existing dialog, form, status and query conventions. The Graph canvas still renders its established legacy graph. Indexed finder calls are independent of canvas data, and Chat answers continue through legacy retrieval. No new navigation destination or provider operation was introduced. Native v2 traversal, complete canonical Timeline playback, broad search and ranking, exhaustive impact analysis, and a general agent-operation registry remain later work. The terminal remains the explicit migration and backup/restore surface. Independent accessibility, physical-device, and screen-reader certification remain open.
