# PRB-072 · Restartable scoped connector sync (disposable)

The pinned PRB-066 `ConnectorSession` validates provider shape and scope, but its pending page/checkpoint is volatile. This SDK fixture uses the existing `Binding`, `Grant`, approved adapter shape and `normalize_page` validation over an explicitly supplied test SQLite connection. It does not discover, migrate or open an ordinary app database, bind a live provider, emit alerts or start a scheduler.

A lane binds local connector, workspace, product, provider, account and resource. Its grant fingerprint also includes ID, generation, expiry and field allowlist. New explicit authorizations do not inherit an older cursor or use that grant’s cached rows. Historical fixture evidence remains present, but there is no read/export API for revoked data. Provider deliveries are deduplicated against immutable exact state/time/fields; a changed payload under the same immutable provider revision is stale, not accepted. A later provider revision with unchanged normalized content records the delivery without duplicating the source’s content revision.

One caller-triggered `advance` claims a bounded durable lease with a monotone fence before one fetch. Provider work runs outside SQLite locks. The fenced transaction commits delivery receipts, content revisions, cursor checksum and last-good time together. Stale provider identity, repeated/cyclic cursor, corrupted checkpoint, grant drift and cancellation do not silently reset a cursor or manufacture success. The cursor checksum detects accidental corruption in this private store, not malicious modification of the whole SQLite file. A private owner integration must serialize final grant checks with committed writes; this fixture gives that boundary explicit call sites and tests.

Transient failure stores a cooldown before returning. A later invocation honors the greater of exponential jittered delay and a valid vendor hint; invalid or unreasonably long hints stop rather than retry earlier. Retry stops at five attempts. A fresh success resets failures. Explicit pause invalidates the live fence and conserves last validated cursor and accumulated cooldown; resume does not clear exhaustion or corrupted state. A valid restarted worker can take an expired lease. Account drift invalidates only the affected lane.

## Evidence

`python -m unittest discover -s tests -p 'test_durable_connector_sync.py'` plus `test_connector_contract.py`.

Disposable tests cover independent accounts with equal report/source IDs, cursor integrity, forged duplicate rejection, one record per changed content, owner pause/restart, backoff with fixed jitter and rate-limit hint, bounded exhaustion, queued cancellation and mid-read/commit expiry, unrecoverable provider drift, an injected disk-full rollback, and takeover fencing. Actual child processes exited before fetch, inside the page transaction and after commit before reply; reopening resumed the exact validated cursor and preserved one content revision per change with the correct last-success timestamp.

Native Settings visibility, installed provider failure/revoke replay, durable real grants and service transaction ownership, external providers and autonomous scheduling remain unqualified. No ordinary schema or manifest was changed.

## Sealed packaged sync replay

`--draft-smoke-durable-connector-sync` is a marker-gated Linux fixture, not an ordinary refresh or provider command. The shared sealed native runner verifies the bundled engine, strips inherited environment/input, enforces a fixed command and accepts only a bounded boolean success marker. The fixture operates in a disposable SQLite directory, using only an in-process fake adapter and fixed test clocks. Separate processes really exit with a pending transaction and after a commit before reply. A late worker loses its expired lease to an independently opened SQLite connection, and restarting retains the validated cursor and last-good state without duplicating the observed source revision. The read-only installed harness checks marker denial and absence of an ordinary workspace. No account, provider, scheduler, command ACL or user-product writer is involved.
