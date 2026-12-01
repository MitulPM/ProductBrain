# Reviewed v2 proposals

PB-010 adds interactive terminal review of the exact bytes of a v2 proposal. [The v2 contract](PROPOSAL_V2.md) still provides standalone validation for authors. The HTTP proposal routes, Graph Updates and bundled Agent Skill continue to use v1. Existing source, timeline, evidence and graph routes continue reading the authoritative legacy store. They do not synthesize or show native v2 records. Native knowledge is persisted for later readers and remains available to workspace-aware review through its canonical IDs.

## Review from a terminal

Start with an initialized workspace and upgrade it explicitly with a fresh backup path. Use a disposable workspace for examples.

```sh
productbrain --db workspace.sqlite3 migrate --backup workspace.pre-v3.sqlite3
productbrain --db workspace.sqlite3 graph review-v2 contracts/examples/proposal-v2-minimal.json --create-product
```

Use `--create-product` only for an explicitly approved new product partition. The CLI prints the proposed product, exact previewed items, digest and local dependency IDs. Enter all or a dependency-complete subset of item IDs, then the rejected IDs if any. Type `APPLY` to confirm exactly those values. EOF or any other confirmation grants no write. There is no approve-all or automation flag for this path. Terminal access is a local operator boundary. It does not establish authenticated human identity or protect against an untrusted process with filesystem and terminal access as the same OS user.

A lost response can be recovered with the exact proposal file and same sets. The order of IDs does not matter.

```sh
productbrain --db workspace.sqlite3 graph receipt-v2 contracts/examples/proposal-v2-minimal.json \
  --accept source-D030 evidence-D030 entity-operator-interview
```

Add `--reject` with the exact IDs if rejection was recorded. A changed file, different selection or conflicting proposal identity is rejected. A receipt does not authorize a write. Standalone validation and the CLI reject agent-supplied review authority.

## What migration 3 owns

Migration 2 remains historical and checksum-stable. Migration 3 adds a workspace incarnation, immutable native receipt ledger and durable protection for dependencies adopted from the legacy store. Native accepted records are authoritative in the canonical tables, including complete typed fields, applicability, direction, time and original submitted metadata. Source content is stored once per native version. Local references resolve to stable IDs. An entity declaration creates an initial revision using its stable entity ID. An entity revision's supplied fields represent changes and its predecessor preserves the basis. Omitted data can be reconstructed through predecessor history. No projection refresh discards native rows.

Adopted legacy sources, versions and exact evidence IDs remain in the authoritative legacy store and are protected in the same transaction that records the native dependencies. The write transaction pins referenced legacy evidence/source versions, predecessor revisions and all legacy versions establishing a required workspace entity. Thus evidence bytes and applicable legacy endpoint/revision identities remain available without copying entire files or creating alternative citation IDs. Same-product keys prevent cross-product references. Legacy lineage is adopted only when explicitly supplied and approved.

**Reset policy:** existing `reset` still clears a legacy-only workspace. A mixed workspace refuses `reset` before deleting any records, even if no legacy references were adopted. There is no legacy-only exception or unrestricted deletion for mixed workspaces in PB-010. Preserve the database, use a separate workspace, or restore a verified snapshot to a new path. Direct deletion or update of a pinned legacy version also fails through SQLite triggers. Out-of-band administrative SQL is outside the supported authority boundary.

## Preview and transaction

The preview refreshes missing legacy-derived rows under `BEGIN IMMEDIATE`, verifies their fingerprints and reference integrity, and keeps native authoritative records untouched. Refresh sets the projected marker to the existing generation. Approved knowledge is never written by preview. The issued authority binds raw UTF-8 bytes by SHA-256, the validated proposal identity and schema, product, full item set and dependency mapping, database path, workspace identity, incarnation and generation. Preview authority is process-local, expires after 15 minutes, and is unavailable after restart or replacement in the same session. Workspace references are verified by actual category, product, type and immutable identity. The optional `base_revision` echoes the decimal workspace generation printed by preview. The shapes of older accepted contracts remain unchanged.

Apply opens `BEGIN IMMEDIATE`, checks exact existing receipt replay and otherwise checks active preview authority, generation, current projection and workspace references again. It verifies exact accepted/rejected IDs and dependency closure, writes only approved changes, advances the generation once, marks native and projected state current and writes one immutable receipt in the same transaction. Receipt time is a system transaction timestamp, distinct from proposed effective and source-reported dates. Any write, projection or receipt failure rolls back dependent rows and generation. Committed legacy writes invalidate an earlier preview; an exact replay adds no knowledge. Concurrent writers serialize. Only the exact successful replay can use an existing receipt.

Supported restore produces a fresh destination and rotates incarnation before atomically creating its final path. A restored ledger returns only receipts actually present in that snapshot. Existing citations remain stable. Manual replacement or copying outside this procedure is unsupported. A new session cannot reuse any old preview. Process-local preview state has no cross-process authority.

## PB-011 handoff

Verify installed interactive/proposal workflows, original and migrated benchmarks, protected artifact digests and acceptance evidence before the public milestone. Native v2 browsing/agent Skill and HTTP integration remain future work. The optional pinned model, independent review, representative-scale and comparative PM-value checks retain their existing limitations. No package version or release is changed by PB-010.
