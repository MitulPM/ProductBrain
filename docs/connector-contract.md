# PRB-066 • Scoped connector contract

At 56dcf6b, the selected-directory reader handles explicit local files, the existing GrantStore
authorizes exact evidence reads for an agent, and source_coverage projects last verified local input.
None qualifies a general provider cursor. Provider scope does not imply an agent/output grant.

The private Python contract takes already trusted adapter code plus a scoped owner grant lookup.
`ProviderIdentity(provider, account, resource)` survives separate from the local workspace, product,
and connector ID in `Binding`. Discover is scoped to a single approved resource; it redacts field
names before showing metadata. Fetch only a bounded page, then re-probe before normalization.
`ready_to_commit` checks the current grant and provider again; `checkpoint` only advances after the
trusted consumer acknowledges the exact pending page. The volatile fixture is not a transactional store.
A future native implementation must serialize its owner API, then verify and commit observations/checkpoint atomically.

Observations preserve immutable provider IDs and versions, permission lineage, source-observed versus local
recorded time, partial coverage, and scalar allowlisted fields. A repeated read of the same provider source and revision does not duplicate an event;
conflicting payloads with one provider key fail closed. An explicit tombstone withdraws availability, while
a failed/missing scope never becomes deletion. Metadata, including titles and reported strings that look like
instructions, is inert data. Fields known to be credentials cannot be granted and are not in output.
The field allowlist is not a general personal-information classifier; real providers need additional review.

A changed grant/account or revocation invalidates pending pages and their cursors. The revoked session can
show the last permitted dated checkpoint without calling a provider. Unregister preserves already retained
observations at its caller; this contract does not persist or purge them. Cancel before or after the
read. Failed pages cannot advance the cursor. Cooldown honors a bounded retry-after; an excessive cooldown
stops rather than retries early. Limits cover page size, normalized text, pagination reads and discovery.
No live provider, native registration, background schedule, credentials, writes, logs or network transport.

Evidence: `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests -p 'test_connector_contract.py'`.
The suite covers fake pagination/dedup, checkpoint refusal, cross-provider IDs, account/repo/workspace/
product/grant mismatch, cancellation, scope revocation and independent local work, expiry, throttling,
metadata redaction, contradictory typed duplicate, and tombstones. Installed Utility / Settings and
real-provider tests remain pending; this is an isolated boundary fixture.
Rollback: revert the three added files. No persisted data or access settings are changed.

## Sealed packaged replay

The pre-seed Linux driver invokes `--draft-smoke-connector-contract` and requires its ten fixed
boolean checks with no ordinary workspace created. The existing sealed runner insists on the private
marker, exact fixture mode, bundled engine bytes, a bounded process and payload, and the boolean-only
response schema. The isolated engine refuses additional arguments or a missing fixture gate.
The fake sidecar checks distinct provider IDs, mismatched authority, cancellation before and during a
page, no checkpoint advance, late revocation, exact typed and dated retention, redaction and explicit
tombstones. No real connector, credential source, or IPC command is registered.
