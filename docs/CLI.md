# Command-line reference

Use `productbrain --help`, `productbrain COMMAND --help` and `productbrain --version`. Put `--db PATH` before the subcommand. Output is JSON for the data commands.

| Commands | Behavior |
|---|---|
| `seed`, `update` | Import base and follow-up synthetic fixtures. |
| `reset` | Clear and reseed the selected workspace. Use only on an expendable database. |
| `import PATH`, `source VERSION`, `timeline` | Import a JSON record array, fetch an immutable version, or list history. |
| `ask QUESTION`, `context QUESTION` | Retrieve using `--mode`, `--as-of` and `--recorded-as-of`. |
| `answer QUESTION` | Optional provider. Use `--send-evidence` to consent and `--no-fallback` to disable fallback. |
| `graph validate PROPOSAL`, `graph preview PROPOSAL` | Validate structure or inspect against the selected workspace. |
| `graph apply PROPOSAL --accept ITEM …` | Human-approved mutation. The CLI also supports `--dry-run` and `--approve-all`. |
| `migrate --backup PATH` | Migrate with a new backup. |
| `evaluate`, `demo` | Run the synthetic evaluation in an isolated store. |
| `serve [--port PORT] [--legacy]` | Start the loopback workbench. |

```sh
productbrain --db productbrain-demo.sqlite3 ask 'Why did we defer social login?' --as-of 2026-03-31
productbrain graph validate proposal.json
```

## Interactive v2 review

After explicit migration 3, use `graph review-v2 PATH` in a terminal to inspect and approve exact item IDs. Use `--create-product` to explicitly establish a new product partition. `graph receipt-v2 PATH --accept ID [ID ...] [--reject ID ...]` recovers an exact committed review. [Reviewed v2 guide](REVIEWED_V2.md)

`reset` keeps its legacy behavior in legacy-only workspaces. It refuses before deleting anything if accepted v2 knowledge exists. Restore to a new file or use a separate workspace.


PB-015 development adds terminal `graph review-identity FILE` and `graph receipt-identity FILE`. The former requires explicit interactive confirmation. Both consume an exact single-action document. [Identity action format and workbench alternative](IDENTITY_REVIEW.md).

Compare explicitly supplied local source content with an exact revision using `productbrain --db workspace.sqlite3 source-plan compare.json`. This performs a read-only comparison and reports direct evidence associations. See the [request and batching contract](SOURCE_UPDATE_PLANNING.md).
