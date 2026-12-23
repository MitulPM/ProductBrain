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
