# ProductBrain graph CLI and API

Validate the proposal with the installed CLI from any working directory:

```sh
productbrain graph validate proposal.json
```

A source checkout also exposes `python -m productbrain graph validate proposal.json`. Validation checks the envelope, scope, source hashes, exact line spans, relations and chronology. The validator is authoritative for constraints beyond the JSON schema. Paths must be relative POSIX paths. Use file paths in `scope.allowed_paths` or explicitly authorized folder prefixes ending in `/`. Supported source extensions are `.md`, `.markdown` and `.txt`. The `content` snapshot must preserve line endings so its UTF-8 bytes match the hash, while evidence quotes join selected lines with `\n`.

For an authorized workspace, use:

```sh
productbrain --db demo.sqlite3 graph preview proposal.json
```

The `--db` argument precedes `graph`. Preview may create an empty database if the path does not exist. Verify the path first.

The browser reviewer lives at `/jobs`. The CLI approval form is `productbrain --db demo.sqlite3 graph apply proposal.json --accept ITEM ...`. Only the human reviewer chooses and approves items. Keep the proposal ID and approval set unchanged when replaying an approval.

Loopback endpoints accept JSON. `POST /api/v4/proposals/validate` and `POST /api/v4/proposals/preview` take `{"proposal": …}`. `POST /api/v4/proposals/apply` takes the same envelope plus `accepted_ids` and optional `rejected_ids`. V1 jobs preview and apply remain available. ProductBrain checks the submitted snapshots and declared scope. The agent is responsible for actual filesystem authorization.
