# SQLite knowledge projection · migration 2

## Decision and baseline

Use a hybrid normalized projection on the existing SQLite file. Immutable legacy versions and v1 receipts remain authoritative. Joining existing payloads for legacy evidence avoids duplicating the original source bytes. Stable identities, revisions, relation endpoints, evidence, product and core time fields are queryable. Variable attributes, applicability and extra metadata use JSON objects. This keeps the existing workspace and supplies structural foreign keys without requiring one table per entity type or an entity-attribute-value model.

A legacy-only JSON extension would preserve familiar reads but leave source and endpoint integrity unenforced. Replacing the legacy store would require reimplementing exact citation and replay behavior. Fully normalized attributes would add joins ahead of representative workloads. Separate graph and vector stores would introduce consistency and backup problems. The chosen projection avoids those costs. It makes no scale claim.

| Existing SQLite structure | Responsibility |
| --- | --- |
| `versions` and `source_history(source_id, recorded_at)` | `Store` lazily initializes these. Content-addressed version ID hashes canonical JSON; source ID identifies the stored logical record. JSON holds content, names, edges, date and optional proposal provenance. |
| `graph_proposal_jobs` | Created lazily by the existing review service. Proposal ID, exact review digest and JSON receipt are inserted alongside approved versions in one transaction. Exact replay leaves this ledger intact. |
| `schema_migrations` | Explicit version, application timestamp and SQL checksum. Migration 1 defines `embeddings`, keyed by model and immutable legacy version, with vector, fingerprint and computed time. |
| Connection policy | Existing default SQLite journal settings stay unchanged. Migration reserves a writer with `BEGIN IMMEDIATE` and enforces foreign keys. Semantic cache and reset already enable them. Legacy source writes and review use their existing connection behavior; triggers do not depend on their FK pragma. |

The application version is **0.0.2**. Existing API generations remain **v1/v2/v4**. The production proposal format remains **1.0** and the standalone contract remains **2.0**. The migration ledger advances from **1 to 2** (migration 3 then adds reviewed v2 support; an initialized pre-ledger database applies all three). The legacy `PRAGMA user_version` remains 0. Workspace generation is independent of all of these.

## Schema and authority after migration

| New structures | Responsibility |
| --- | --- |
| `knowledge_projection`, `knowledge_products` | Local workspace installation identity, current/projected generations and product partitions. One workspace per file. Empty product key denotes unclassified legacy records. |
| `knowledge_sources`, `knowledge_source_versions`, `knowledge_passages` | Logical source, exact immutable revision, same-source predecessor and exact passage. Legacy versions reference their original payload. Native test fixtures store bytes once per revision. |
| `knowledge_identities`, `knowledge_revisions`, `knowledge_revision_evidence` | Stable category identity, revision identity and predecessor, directed endpoints, structured attributes and applicability, passage links and recorded/effective fields. |
| `knowledge_evidence_lineage`, `knowledge_lineage_basis` | Explicit scoped lineage metadata and passage/basis links. Legacy migration creates no correction or independence assertions. |
| `knowledge_projection_limits` | Per-version compatibility limitations anchored to immutable legacy data. Source content remains accessible through the original version store. |

Primary and foreign keys preserve product and category context, including the same-product edge endpoints and evidence/source/revision references. JSON structure and basic endpoint shape are constrained; applicability and semantic integrity still need canonical model checks at future writes. The only added secondary indexes cover passage-by-version lookup, evidence-to-revision association and legacy-version associations for cascade maintenance. Migration creates the empty legacy receipt table if absent so its triggers can be installed atomically, preserving existing empty ledger behavior.

Legacy projections deterministically follow `versions`, excluding the new workspace ID and migration timestamps. The same legacy input can regenerate equivalent logical data by applying migration 2 to an equivalent pre-migration database. A successful fresh migration records generation 0 for the committed snapshot under the migration lock. PB-009 does not expose same-file reprojection. Migrating again with a current projection is a no-op; migrating again with a stale projection reports it and leaves it unavailable. PB-010 must either rebuild the stale projection from the *current* authoritative state under lock or refuse to issue a preview requiring it. Restoring the original backup is for recovery, never a freshness shortcut for newer changes.

## Identity, evidence and temporal preservation

- Logical source IDs, immutable version IDs and `version#text` remain unchanged. Each projected source version points to the existing payload and each passage to that version. Preserve original per-item agent span ID, quote, inclusive coordinates, relative label, snapshot and fingerprint. Content and payload fingerprints are checked separately during backfill. Direct legacy lookup resolves exactly; product mismatch does not fall back to a different partition.
- Existing graph entity IDs are used verbatim, within reliably established partitions. Use accepted proposal provenance where present. Ordinary legacy imports have no production product association and stay unclassified, regardless of name or ID prefix. Names are display values, never a merge key. A legacy source ID is retained as stored, including per-item IDs; no assignment to an imagined global original file is made.
- Claims use their legacy stable per-span record ID as a conservative compatibility identity and retain the original proposal item ID. Relations preserve the existing graph hash convention and record the exact old retrieval edge ID where applicable. Inferred edges retain their origin and status; no asserted edge is fabricated. Repeated extraction in an original payload remains intact even if one projection row represents the repeated exact edge. Compatibility diagnostics include unclassified product, untyped endpoint, unsupported legacy predicate, repeated edge, unclassified locator and unresolved claim or relation context. They contain codes and version IDs, not source text.
- Historical versions remain separate and original `recorded_at`, day-precision `date` and source-reported provenance remain distinct. No effective end, predecessor authority, scope, denominator, effort or validation criteria are invented. Native fixtures can record bounds/title/applicability and explicit lineage using JSON plus queryable temporal fields. The migration does not execute scoped supersession or select winners. Legacy values and receipts remain reconstructable from unchanged authoritative payloads.

## Run and recover

For an existing initialized workspace, stop writers or let the immediate transaction acquire the writer slot. Choose an unused backup path on writable storage.

```sh
python -m productbrain --db /path/to/workspace.sqlite3 migrate --backup /path/to/workspace.pre-2.sqlite3
```

An empty workspace can first be initialized using the existing `Store(path)` or normal workbench initialization. Migration runs integrity and supported-ledger preflight, creates and integrity-checks an exclusive SQLite backup, creates schema statements without `executescript`, verifies fingerprints, presence of all compatible versions/passages, revision evidence links and foreign keys, then records the migration marker and commits. Failure rolls back the transaction, including schema and marker, and leaves a successfully copied backup available. Tests reopen an independently migrated database through existing CLI and loopback API. The migration does not run when simply opening the workbench.

The existing restore helper copies to a new file, leaving both the backup and any existing destination intact.

```sh
python -c 'from productbrain.migrations import restore; import sys; print(restore(sys.argv[1], sys.argv[2]))' /path/to/workspace.pre-2.sqlite3 /path/to/restored.sqlite3
```

Use the restored file explicitly after verifying it, and retain the migrated database for recovery of any later writes. There is no automatic downgrade. Preflight failure and backup failure prevent migration. Constraint failure rolls back with a migration-specific diagnostic. Projection validation failures leave no completion marker. Interrupted child-process recovery was tested through a real journal-backed SQLite file. Power loss, disk corruption after commit and network filesystems were not simulated.

## Legacy writes and PB-010

| Path after migration | Disposition |
| --- | --- |
| Legacy import, seed, update, accepted v1 proposal, reset | Changes to `versions` or the v1 receipt table increment generation within the originating transaction. Any new committed change makes the projection stale. Reset cascades cache and compatibility revision/evidence rows with the existing FK-enabled connection. |
| Duplicate import, preview, exact replay, rollback | No committed knowledge change, no generation advance. |
| Embedding writes | Derived cache only, no generation advance. |
| v2 application/preview | Unsupported through production paths. Internal native fixtures are representation tests only. |

`projection.state` reads workspace and generations. `resolve_legacy` requires a caller-owned SQL transaction so the freshness check and data lookup share one read snapshot. It refuses stale projections. Legacy production paths continue to read authoritative records directly.

PB-010 must verify the actual local workspace identity and current generation, verify product isolation and typed references against the current data, and refuse or rebuild stale projections inside an approved transaction. The counter may advance more than once per transaction. Compare tokens for equality rather than treating the difference as a transaction count. Native writes must atomically advance generation, preserve or refresh the projection and record authoritative receipts. A future rollback/restore fork needs distinct preview authority even if a cloned SQLite file retains the same workspace ID and generation. Bind exact proposal bytes, accepted/rejected set, review authority, base revision and canonical/legacy read compatibility into preview, apply and replay. Resets involving future native rows, cross-product authorized linking, projection refresh, scope equivalence, policy authority and immutable v2 receipt format need explicit decisions. No preview tokens or application flow are provided here.

## Migration 3 follow-up

[Reviewed v2 application](REVIEWED_V2.md) introduces native authoritative rows, protected dependency ownership, incarnation and independent receipts. Refresh is available internally under the review lock. Mixed workspace reset explicitly refuses before deletion.
