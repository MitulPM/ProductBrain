# Durable local build finding

From an existing recorded build mismatch, choose another independently observed
build in the same environment under the same approved baseline/check receipts.
The comparison can be prepared and explicitly run as a durable local finding.
The finding records the selected check matched in that selected build, retains
the original mismatch, other independently reviewed outcome, exact report
identities and observations, and accepted source pins. The cause, replacement,
and current deployment remain unknown. It never changes policy, verifies a
new build, starts an agent, or sends anything.

The ordinary authenticated owner alone prepares and runs/cancels the separate
(local-build-investigations-v1.sqlite3) typed LocalJobs store. Each input is
bound to exact product/case, stable workspace identity, receipt and report
digests. The same exact input reopens one result, even after lost acknowledgement.
Pending work does not run on startup; an expired lease can be reclaimed by an
explicit Run or resume finding. Old fences cannot complete. This store is
not the never-launched manual investigation drain store. A stale or foreign
scope is withheld, not replaced. A closed-workspace backup may preserve a
validated v1 journal as sealed historical-only database; restored work is
never runnable or granted authority.

Private qualification: actual independent disposable guest/comment canaries,
SQLite process exit after result commit without returning an acknowledgement,
cold exact replay twice and unchanged original/approval/evidence journals.
Ordinary Chromium exercises the production route and exact saved receipt
lookup; it is not the installed Tauri transport. Hosted native mandatory
marker `PRODUCTBRAIN_ORDINARY_LOCAL_BUILD_FINDING_PASS` exercises local framed
IPC disconnect without reading reply and fresh packaged owner + GUI receipt
lookup. The transport proof is not external network or physical suspend.

## Candidate comparison

Original historical DBOS 3.8.0 versus explicit local rows comparison is
documented in local-job-recovery.md. `experiments/compare_local_jobs_restore.py`
reuses its four crash points and fixture body. The new harness measures cold
snapshot/restoration of every existing database after child exit, resumes the
original and restored copies twice and checks one effect and identical
receipts. Run only in a separately reviewed credential-free/network-disabled
disposable environment with pinned DBOS 3.8.0. The optional
`--explicit-only` run is not a comparative result. DBOS remains absent locally;
no fresh two-arm result, historical pre-selection proof or physical suspend
is claimed. No DBOS runtime dependency is added.

### Durable-work comparison prerequisites

The Stage 1 preview acquired a review-only, exact public wheel manifest for the
DBOS comparison. The frozen manifest is `experiments/dbos_comparison_wheels.reviewed.json`.
The next independent draft-preview job verifies only those exact public wheels,
uses a disposable offline virtual environment, and runs synthetic explicit/DBOS
SQLite recovery comparison. It does not install DBOS in the product or qualify
live provider access, physical sleep, or historical pre-decision timing. The
completed Stage 1 acquisition remains reproducible using its source script, but
is not automatically repeated when Stage 2 already verifies the frozen bytes.
