# PRB-086 · Released-workspace migration rehearsal

Status: **historical source qualification only; modern migration and release remain off**.
PRB-003/008 and PRB-085 are entry dependencies, not satisfied by this rehearsal. No Desktop
migration route or setting is enabled; no actual user data, file pack, installer or account was used.

## Trace and retained behavior

- v0.0.1 `20e337014068f113696ab7869a8c518b7eeeb830`: published CLI calls
  `productbrain.migrations.migrate` / `restore`; SQLite user_version 0 and
  `schema_migrations` checksum ledger for migration 1.
- v0.0.2 `605df55b43b7c52028cabe263fe224f84feb0c26`: same CLI boundary; immutable
  native receipts, legacy pin dependencies, additive projection and review storage in
  migrations 2–3. `ReviewSession` rechecks incarnation and exact scope/selection;
  `review_storage.reset_guard` refuses deleting accepted mixed legacy/native data.
- DL-084 checkpoint `ea70b8ada5a51fb00d5ddb5ba9747ec7d75bf401`: existing
  `legacy_snapshot` inventory/export/recovery tests prove synthetic end-to-end file
  behavior at the Python boundary. Transfer to current Settings still unqualified.
- Production pin `bd5ddbd`: `draft_store.DraftStore` carries independent user_version 1
  draft data and rejects preexisting unversioned tables. There is no supported
  published-legacy-to-native schema adapter at this pin. Never open a mixed/latest
  candidate under the older CLI or treat changing a binary as changing its schema.

Trace dispositions: PB-009 and PB-081 reuse historical adapter and tests, without porting their
writes into the production engine. DL-083 and DL-084 reuse the pinned JSON export and
copy/recovery source tests. DL-068 Lab UI lineage and original-version handoffs need a
separate installed replay. BP-040 is the bounded disposable rehearsal below.

## Reproduce and inspect

From this checkout, run with **trusted local Git object repositories**, not file/database paths:

```sh
python scripts/qualify_legacy_migration.py /local/production-repo --lab-repo /local/rebuild-repo
python -m unittest discover -s tests -p test_connector_contract.py
python -m unittest discover -s tests -p test_durable_connector_sync.py
```

Observed under Linux x86-64 6.18.64, Python 3.12.16, SQLite 3.55.0. Historical
baseline before changes: 2 published migration tests passed per release. Final:
4 release migration tests, 11 native v2 review tests, 5 pinned Lab source tests,
and 19 separate connector boundary tests passed. Two forward replays apply
`[2, 3]` (v0.0.1 schema-1 fixture) and `[1, 2, 3]` (v0.0.2 unmigrated fixture).
Reruns apply no steps. All migration checksums are compared with actual pinned SQL
and printed with the synthetic locator. Rehearsal uses a SQLite backup rather than
a main-file clone; committed WAL data is present, uncommitted rows stay out.
Low-space preflight creates nothing. Interruption after backup and after backfill
leaves the candidate byte-identical and backups readable. A corrupted backup is
rejected before restore; a bounded verified copy restores independently. Original
synthetic DB digests, exact CRLF citation, legacy history and receipt rows match.
v2 tests preserve native immutable receipts, reject mixed reset, verify foreign
keys and exact `version#text`, and revoke old previews via a new incarnation.
Prior v0.0.1 **source CLI**, not packaged binary, opened its compatible restored
backup with identical citation text. Queued connector revoke cancels work without
another read; unrelated local work stays isolated at the boundary.

## Remaining gates and recovery

Do not infer full fidelity for endorsements/roles not separately mapped, attachment or
blob trees, unsupported or unversioned layouts, physical crashes/fsync, desktop resource
promotion, signed package provenance or old packaged installers. Separate Settings
recovery, Lab browser import, keyboard/accessibility, human trial, Windows and macOS
remain untested here. Do not expose owners to migration until explicit approval,
blob/role mapping, signed original binary provenance, tested old-binary restore,
and actual installer plus adverse-device checks are available.

On failure stop the affected migration. Keep old binaries and original files sealed.
Recover only from a verified backup into a new location using its known compatible
binary. Do not reset a mixed workspace. Review changes since backup and invalidate
all prior previews before reconnecting authority. This change is a developer runner
and documentation only; rollback is a code revert without a schema or data action.
