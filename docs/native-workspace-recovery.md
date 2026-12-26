# Bounded offline native recovery (Linux)

The offline engine CLI is an owner-invoked recovery boundary, not installed Settings recovery,
migration of a published release, or promotion into the current desktop workspace.
Use only disposable test workspaces during qualification. The live product still
opens its existing fixed app-data workspace; do not substitute recovered files for it.

Close the selected workspace first. In an existing owner-only 0700 parent directory:

```sh
python scripts/recover_native_workspace.py backup /absolute/workspace /absolute/private/new-backup
# Retain the printed fingerprint independently of the backup.
python scripts/recover_native_workspace.py recover /absolute/private/new-backup /absolute/private/new-recovery --manifest-sha256 <previously-retained-fingerprint>
```

Only the explicitly inventoried current SQLite stores are supported. Unknown
files, runtime identity or credentials, SQLite sidecars, unsafe permissions,
unexpected active schema, or a competing writer cause refusal. Ordinary SQLite
0644 source files are supported only inside the locked owner-only 0700 source root;
backup and recovery output files remain private 0600/0400, and original modes are
never changed. Approval, check,
report, proposal and correction journals are sealed read-only in
`historical-not-authority`, never placed at the active database names. The
recovered draft/evidence bytes are independently checked, and the prior
approval preview cannot authorize a new incarnation. No grant, owner key or
session is restored. The new folder is published atomically with Linux
no-replace rename while its one-writer lock remains held; existing targets
are never touched. Keep the original and the sealed backup. A caller must
retain the manifest fingerprint independently, not trust a newly supplied
fingerprint from an untrusted backup. This is integrity, not signing.

The installed engine accepts exactly one bounded JSON request via stdin with `--workspace-recovery`. Choices are `inspect_configuration` (no paths or workspace access), `create_backup` and `restore_backup`. The latter two require explicit absolute `source` and new `destination`; restore additionally requires the retained `manifest_sha256`. Ordinary Settings can read the installed engine configuration only; no renderer/agent transport or automatic fallback exposes the write actions. The read-only response is an implementation contract, not a backup integrity or workspace compatibility result. The source CLI is a convenience equivalent. Hosted Linux qualification exercises the exact installed engine with two independent recovery-writer processes, owner denial while live, exact historical receipt and unapproved restored owner state.

The focused process-race test holds the source lock, creates a real backup,
recovers exact draft, CRLF evidence and an archived receipt, launches two
independent writer contenders at actual destination publication, rejects both,
then opens the restored directory with a distinct identity. Stale approval
confirmation and corrupted or wrong-fingerprint copies are refused. Run
`python -m unittest discover -s tests -p test_workspace_recovery.py -v`.

Remaining: ordinary Settings create/open/export and installed keyboard proof,
multi-workspace chooser/explicit authority review, signed prior-binary
compatibility, full historical/attachment/link mapping, crash injection at
every import/restore boundary, storage denial UI, and cross-platform behavior.
A recovered folder containing historical data is not itself a supported source
for another backup. No real workspace migration is authorized.

Private What-if models are stored separately in `local-private-variants-v1.sqlite3`.
This journal contains owner-authored simulation inputs and private variant edits,
not product approval or agent permissions. It is **not yet inventoried** by the
offline recovery format. Creating a backup of a workspace with this journal
refuses the entire operation without creating a destination or altering the
source, rather than silently omitting private work. Keep the original workspace
intact; do not delete or relocate its journal to force a backup. Supporting safe
historical recovery of this journal requires a separately qualified design.

## Verify a sealed backup in the installed owner application

Settings → Backups and recovery → Check a backup accepts the manifest fingerprint
retained separately when the supported offline backup was created. Select the
sealed backup directory in the native chooser. The application checks the exact
manifest, private bounded inventory, file hashes and SQLite integrity using
private temporary copies; it does not open the backup as a workspace.

If the review succeeds, explicitly choose a private recovery parent. The fixed
new child named `ProductBrain-recovered` is published atomically without
replacement after rechecking the exact reviewed backup. Cancelling consumes
the review; inspect again before another attempt. If confirmation is lost,
check the selected parent instead of assuming an absent or failed restore.

The current workspace is never switched, overwritten, or migrated. The
recovered directory is a separate supported native workspace that can be
inspected with the installed offline/local-owner tools. Current draft and
evidence bytes are retained; previous approval, reviewed checks, build records,
corrections, proposals and product statements are stored under
`historical-not-authority` and never confer current authority. Unknown files,
including grant/credential databases or tokens, are refused rather than
silently omitted. Recovery is limited to the existing backup format and
supported schema inventory; it does not make arbitrary workspaces, historical
formats or external credentials compatible.

The legacy archive inspector and read-only CLI configuration remain separate
from this operation.

If a draft save fails, expand the portable/local copy and select **Save private
draft copy**. The native folder chooser writes the exact current unsaved JSON
as `ProductBrain-unsaved-draft.json` in a separately selected private folder.
This operation is independent of the draft database, does not confirm a saved
revision or approval, and does not overwrite an existing file. You can keep
editing or explicitly retry the original save after resolving storage denial.

### Pause new evidence

In an open product, Settings → Sources → Pause new evidence requires explicit local-owner confirmation. It prevents new attachments, staging, retaining staged bytes as evidence, and selected-source grants or refreshes. A queued local read is cancelled; previous permissions are not restored by resuming. A prior staging selection cannot resume reading the folder; choose it again. If storage prevents confirming a durable pause, the existing in-memory grant or queue is cancelled anyway, and Settings requires a recheck. Existing exact citations and already retained bytes stay accessible. Staged copies can still be inspected or discarded without reading their original files.

The optional local policy in the evidence database identifies the product and its revision. It is created only by an explicit owner confirmation; legacy evidence databases without it retain their existing behavior. Immutable passage reads do not depend on the policy. A malformed policy prevents new ingestion rather than silently enabling it. A sealed compatible backup preserves an explicit pause, without restoring live source authority; older builds that do not recognize the additive policy schema cannot be used to qualify or enforce its recovery. Do not downgrade a paused workspace and assume the restriction survives. Resume requires a new explicit confirmation and a new source selection and permission for any further refresh.

## Closed selected-source staging and old grants

A workspace that has retained a selected local source can contain
`discovery-staging-v1.sqlite3`. A supported backup preserves that journal
byte-for-byte in the sealed local inventory; restore places it only at
`historical-not-authority/discovery-staging-v1.sqlite3` (0400).
Only the exact known schema, scoped product, valid relative staging metadata,
and staged content already kept as matching immutable evidence are supported.
Flagged, unreviewed, foreign, incompatible or missing retained evidence causes
the whole backup or restore to refuse. Do not remove or alter source journals
to get around refusal. The sealed history is a private local copy, not a
sanitized public export or encrypted backup.

This preserves historical bytes, not the staged batch or file-selection
authority. A selected-file connector grant belongs to the live owner session;
the backup refuses while that workspace is open, and never copies owner
records or an unknown credential file. New recovered owner incarnation has no
selection, queue or grant, and replaying the exact prior selection for queue,
run or authorization is denied without opening the selected source. Exact kept
evidence remains readable; new file access requires a fresh owner selection and
authorization. The normal Settings backup review describes this limitation;
the configuration inventory explicitly lists staging as sealed history only.
