# Product statement owner contract (local candidate)

This candidate is an independent product-intent journal, **not** a case
baseline, a knowledge import, a goal measurement, a provider integration, or
a measured result. The ordinary Product surface reaches five narrow
operations only through existing authenticated desktop IPC. Host grants,
CLI and MCP do not register these operations. Installed native qualification
is pending; the current candidate has no release authority.

## Scope and clocks

The sole eligible caller is the existing serialized desktop workspace owner
inside the own_workspace lock, supplying its actual descriptor-backed
ApprovalOwner, never an identity/session from the renderer. The adapter
checks the descriptor directory device/inode, private ownership, and product
identity from draft_workspace; the owner service still must hold the writer
lock throughout. The local same-user OS compromise threat is outside this
existing trust boundary.

V1 supports at most one active purpose and one active goal in the selected
product. A purpose/goal is owner-selected exact retained source wording,
**not a measured outcome**. No inferred wording or implicit approval.
Approval of the first statement, supersession of an exact previous receipt,
and revocation of an exact previous receipt are separate explicit operations.
An owner must supply a reason and effective UTC time; future scheduling and
effective times before the prior head are refused. Review time is fixed in
the reviewed digest; actual commit time is owner clock, bound separately in
the immutable record digest. No backdated insertion before a prior event or
implicit fallback to an older superseded statement.

## Review and transaction

Prepare is read-only. One owner-local random nonce and canonical SHA-256
digest bind the scoped operation, exact previous head, owner workspace
identity/session, policy version, category, reason, effective/review time,
exact selected source ID/revision/range/full and passage digests/quote. Only
the returned review copy is visible to a future UI. At most sixteen pending
contexts, five-minute lifetime, and no pending token survives owner restart.
No journal exists just from preparing.

Confirm requires the exact digest, opaque attempt, explicit confirmation
choice, and same category/product/session. It rechecks exact current scope,
source and prior head under the SQLite write transaction before append and
rechecks the source after append before commit. An explicitly corrected
citation cannot silently substitute text. Competing reviewed heads lose
without changing the committed record; duplicate exact committed attempt
returns only its receipt and recorded time. A different attempt cannot replay
a consumed digest. Revocation records no new citation; it can remove an
already stale head but cannot authorize any new wording. A correction
invalidates current approved wording and preserves historical original
citation metadata. History exposes no current authority.

## Private database and recovery

File: product-statements-v1.sqlite3, private regular owner-only 0600,
single link, SQLite user_version=1, no migration. Exact schema is _SCHEMA
in engine/python/product_statement_owner.py: events WITHOUT ROWID with
primary key (product,category,sequence), global unique receipt, attempt
and review_digest, recorded UTC, record_digest, canonical body; immutable
UPDATE/DELETE refusal triggers. SQL text and version are checked on every
open. Each event validates the product/workspace binding, category, sequence,
previous receipt chain, exact decision and record digests, clocks and
operation. Max 1000 events per category, exact passages ≤4096 UTF-8 bytes;
unknown, malformed, oversized or unsupported content fails closed.

A failed or killed first confirmation may leave exactly empty version 0
after SQLite rollback; this is unknown/no authority and only a new explicit
review may initialize the journal. Mid-transaction process death must
preserve the prior committed head. A copied journal in a different workspace
fails the original workspace binding and **never** conveys current authority.

The recovery registry recognizes only the exact v1 statement schema. It
copies exact cold journal bytes into a verified backup manifest and restores
them only inside the sealed historical-not-authority folder (0400), never
the active journal path. Unsupported schemas and empty v0 rollback remnants
fail closed rather than being silently skipped. The current history method
is a bounded core read, not exposed through IPC. The ordinary owner route
exposes a two-category current summary, at most 20 verified source revisions,
prepare/confirm/decline, with source and approval recheck around reopening.
The source reader exposes the exact current receipt, recorded/effective UTC
and owner reason through contextual approval disclosure.
A source correction withholds current wording. Native keyboard and restart
qualification remains mandatory before integration.


## Ordinary statement history

Product intent offers a read-only Purpose or Goal history for the selected
product. It shows up to the latest 20 decisions: exact receipt and predecessor,
owner reason, and separate effective and recorded UTC dates. Opening evidence
rechecks the original exact source, source identity, revision digest and passage
bytes; a linked correction is identified without substituting the corrected
wording. Historical text cannot become current again through this view.
A missing or changed original is withheld. Cross-product/category and arbitrary
evidence lookup are denied. This is not a general product history/cutoff explorer
or approval restore, and a goal is not a measured outcome.
