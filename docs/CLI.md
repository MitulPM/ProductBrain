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
