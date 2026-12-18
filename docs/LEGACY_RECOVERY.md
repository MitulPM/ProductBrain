# Keep or recover an existing evidence workspace

Decision Lab doesn't replace the graph, the legacy source store, or reviewed
knowledge transactions. Existing evidence and receipts remain in SQLite.
On the development branch, open `/chat` or use the explicit React and native
launch modes when you need those workflows:

```sh
python -m productbrain --db workspace.sqlite3 serve --workbench
python -m productbrain --db workspace.sqlite3 serve --legacy
```

Run one server at a time or choose a different port. Use a fresh database
path for a demo. The React path needs built assets; the native path doesn't.
The published 0.0.2 wheel predates the `--workbench` flag and already opens
its React workbench with plain `serve`.

## Prepare one old decision for the new workspace

Use a closed disposable SQLite backup, not a live file, and keep the
original. The dry run refuses any WAL, shared-memory or journal sidecar
and doesn't open the source backup in SQLite.

```sh
python -m productbrain legacy-dry-run workspace-backup.sqlite3
python -m productbrain legacy-draft workspace-backup.sqlite3 --source-sha256 HASH --version-id VERSION --out new-draft.json
```

Replace HASH and VERSION with the exact values from the dry-run report.
The export refuses a different backup, a non-decision, or an existing output
file. It keeps the exact cited source as evidence and leaves acceptance and
unmapped case fields open. Open the new file explicitly in Decision Lab.
The backup is unchanged; other evidence and review receipts aren't imported.

If you need to migrate or restore a legacy database itself rather than
prepare a draft, use the existing
[database migration and recovery guide](KNOWLEDGE_PROJECTION.md). Work on
a copy first, preserve the original, and restore into a new path.
