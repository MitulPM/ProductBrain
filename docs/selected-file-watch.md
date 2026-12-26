# PRB-067 · Selected local evidence changes

The pinned tree’s existing native folder chooser and `selected_files` manual preview/staging were read-only with bounded, no-symlink file reads. There was no authorized transition between a changed local source and its earlier exact evidence. No existing chooser, watcher UI, scheduler, file inventory or startup behavior is changed here.

`SelectedFileWatch` is a private owner-service core. Its caller supplies the actual user-selected root, exact already accepted preview entries, accepted evidence digests and receipts, scoped source-to-case links, and a current grant resolver. The selection digest binds each chosen path and immutable baseline to its authorized source and affected case IDs. Grant comparison fences workspace, product, authority generation, selection, root fingerprint and monotonic expiry. Source notifications are merely opaque IDs; paths must never be supplied by a provider or returned to the client. PRB-066 compatibility is at this boundary: the owner service can project a successful result’s opaque `source_id` plus immutable evidence `revision` as a normalized local provider observation, without invoking generic provider discovery on the filesystem.

An explicit `tick()` coalesces repeated hints. `tick(reconcile=True)` rotates only over those accepted selections and reserves a slot even with ready hints, so missed events can be reconciled on a future authorized wake. It never enumerates a directory. Each run checks at most four files and reads at most four 128 KiB texts. It reopens the authorized root without following symlinks, pins the root and unique selected parent identities (including across inode reuse), checks leaf size/type/hard links, reads exact stable UTF-8 through the existing helper, then verifies the root and current leaf stamp again. A stable editor atomic save at the same selected name can be detected; a rename does not grant access to the new name. A missing, replaced directory, invalid or unreadable file cannot delete or overwrite earlier evidence. Uncertain reads or commit failures report partial work and can be retried on reconciliation.

When the digest changes, a local staging callback receives one immutable observation of that source, the exact previous reference, only the selected affected cases and a stable dedupe receipt. It must run serialized with grant changes and recheck the authorization at commit. `stage_local_evidence` checks the existing evidence’s exact digest, then adds an immutable byte revision via the current EvidenceStore. It does not edit accepted product knowledge, mutate case links, or send an update. If the text reverts, EvidenceStore reuses the historical matching revision; the new observed transition remains distinct. Disabling or revoking releases pinned descriptors and clears hints; the existing explicit manual refresh path remains available.

Run `python -m unittest discover -s tests -p 'test_selected_file*.py'`. Disposable tests exercise one affected case and byte-exact historical passage, coalescing, a six-file wake replay, atomic replacement, missing/renamed/symlinked/invalid files and replaced roots, revocation or expiry during reading, fail-closed staging, replay/reversion and manual recovery.

No file watcher subprocess, OS event listener, background timer, full-root descriptor traversal, upload or live account was introduced. Production scheduling and durable notification/change-sequence checkpoints, owner transaction wiring, real case alerts, and installed Evidence filtering/paging/failure replay are pending. Restart currently requires re-establishing the approved baseline through the owner workflow.

## Sealed packaged check

`--draft-smoke-selected-file-watch` requires the existing isolated native fixture marker and exact fixed arguments. It uses the shared sealed replay runner (verified packaged engine, empty stdin, private directory, bounded output/time, successful boolean allowlist) before entering the ordinary workspace path. Its engine stage owns only a temporary synthetic selected folder and an in-memory EvidenceStore. It verifies a coalesced edit with byte-exact retained history, rejects a change during read and a symlink, reconciles the missed edit using the preselected opaque source, verifies old authority cannot stage after revocation, and records no enumeration or unrelated-file open. The output contains no path, bytes or evidence handles. No ACL, installed watcher daemon, UI, alternate account or real case alert is enabled by this replay.

### Missed leaf notifications in ordinary Settings

The explicit notification grant now reconciles stat metadata for its single
already selected regular leaf at most every two seconds while the ordinary
visible Settings poll/resume is active. Real notification hints may trigger
an earlier metadata check. The owner reopens the original directory chain
without following symlinks or enumerating names, verifies the already pinned
root and parent identities, and compares device, inode, size, mtime and ctime.
Changed stamps queue a fresh bounded debounce; repeated same-stamp polls do
not postpone it. An invalid or substituted root, parent, symlink or hardlink
withdraws the local source grant, with no new path disclosure. Atomic editor
replacement of the exact regular selected leaf remains a queued hint; only
an explicit Run reads and verifies the actual stable bytes and hashes before
staging the linked source change. Nothing runs automatically when Settings is
closed or during suspend; on visible resume the ordinary poll performs the
bounded metadata check. No background content reads, inferred behavior,
automatic approval, or real provider integration.

Disposable source tests exercise an intentionally missed real leaf event,
atomic replacement, repeated polls, inode replacement denial, revoke, stable
hash dedupe and linked case-only staging. The ordinary browser test
`--linked-local-watch --missed-local-notification` closes the disposable
test bridge listener before writing the selected leaf and checks the normal
Settings polling path, explicit refresh, exact correction and original
passage, no unrelated case mutation, and revoke. This is not installed
native missed-event qualification.

### Suspend-inclusive local source permission

For ordinary single-source permission, the owner service uses Linux
CLOCK_BOOTTIME (seconds since boot, including suspended time) instead of
CLOCK_MONOTONIC for the 60/600-second authority deadline. The same clock is
used at grant creation, status, metadata and content gates and the existing pre-ingest
fence. The existing debounce and reconciliation clock remains separate and
unchanged. UTC timestamps explain when permission was granted; they are not
an authority clock. An unavailable suspend-inclusive clock withdraws the
selection rather than silently extending or restoring its grant.

This is a targeted permission safety change, not an operating-system
lifecycle monitor. Threading timer cleanup may resume late after suspend;
every subsequent owner request and every observation gate still denies the
expired grant before use. Kernel notifications remain hints only; an
expiration callback never reads or queues content. Physical sleep, closed
window monitoring, host networking changes, automatic provider scheduling,
expiry during the storage transaction itself and installed resume
qualification are not claimed.

### Foreground metadata status is not a background schedule

A notification grant reports the last successful metadata-only stat separately
from the last content verification. Before any successful stat, that timestamp
is absent. The next periodic stat's relative eligibility is shown only for the
current authorized single selected source, with visible Settings polling; file
hints may prompt an earlier metadata check. If permission expires before that
interval, there is no next periodic check within the current grant. Reading
this status neither performs a stat nor creates a schedule. Revocation,
expiry, incompatible generation or unavailable authority removes the metadata
status; no future grant is recovered from it. The UTC time is explanatory,
not an authority clock or an observed source content revision.

Background work remains Off. No new timer, OS lifecycle observer, hidden
window restore route, autostart, content fetch, provider or automatic
approval is introduced. Physical suspend/restore, offline/resume and actual
closed-window monitoring remain unqualified.
