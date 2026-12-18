# Install and run ProductBrain

The base application needs Python 3.11 or newer, SQLite through the Python standard library and a modern browser. The wheel includes the React frontend. Build from source with Node 24 and npm plus Python and the pinned build backend. Use Python 3.14 for the verified optional semantic dependency set.

## Try the development rebuild

Use a new checkout so these commands don't change an existing workspace:

```sh
git clone --branch rebuild/decision-lab --single-branch https://github.com/MitulPM/ProductBrain.git
cd ProductBrain
python -m productbrain serve
```

Open the loopback address printed in the terminal. Or open
`decision-lab/index.html` directly; no server is needed. Use the
[Decision Lab walkthrough](DECISION_LAB.md) to make and reopen a card.
This is a development branch, not the released wheel described below.

To build the previous React compatibility interface in a source checkout,
run `npm --prefix web ci` and `npm --prefix web run build` with Node 24.
Then use `python -m productbrain serve --workbench`. The existing native
`serve --legacy` launch doesn't need a React build. The standalone page
doesn't open SQLite until a compatibility API is requested.

## Install from GitHub (published 0.0.2)

```sh
uv tool install https://github.com/MitulPM/ProductBrain/releases/download/v0.0.2/productbrain-0.0.2-py3-none-any.whl
```

The [release assets](https://github.com/MitulPM/ProductBrain/releases/tag/v0.0.2) include the wheel, source distribution and SHA-256 checksums.

## Install local release artifacts

```sh
uv tool install ./productbrain-0.0.2-py3-none-any.whl
```

Or install inside a Python virtual environment:

```sh
python -m venv .venv
.venv/bin/python -m pip install ./productbrain-0.0.2-py3-none-any.whl
.venv/bin/productbrain --version
```

On Windows use the virtual environment's `Scripts` directory. A prepared source distribution includes built assets and can be installed with `python -m pip install ./productbrain-0.0.2.tar.gz` in a fresh virtual environment with network access to provision the pinned build backend. For a checkout build, follow [Development](DEVELOPMENT.md).

## First run

Use a fresh directory and database filename:

```sh
productbrain --version
productbrain --db productbrain-demo.sqlite3 seed
productbrain --db productbrain-demo.sqlite3 update
productbrain --db productbrain-demo.sqlite3 serve
```

Open [the workbench](http://127.0.0.1:8000/chat). Evidence needs no model or key. Stop the server with Ctrl+C. See the [user guide](WORKBENCH.md).

## Optional MiniLM

Install the same wheel with its `semantic` extra in the Python environment used to run ProductBrain. Download `tokenizer.json` and `onnx/model.onnx` from the pinned [MiniLM snapshot](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) into one local directory under the names `tokenizer.json` and `model.onnx`. Set `PRODUCTBRAIN_EMBEDDINGS_DIR` to that directory. The adapter verifies both files. Before the first semantic query on a database, run `productbrain --db workspace.sqlite3 migrate --backup workspace-before-migration.sqlite3` with a fresh backup filename. Then run `productbrain --db workspace.sqlite3 ask "What changed?" --mode semantic`. The migration is explicit even for a newly seeded database. See [configuration](CONFIGURATION.md) and [optional Answer](ANSWER_PROVIDER.md).

## Upgrade or uninstall

Back up the database before installing a different build. Install the replacement wheel with the same tool and run the documented migration when required. Use `uv tool uninstall productbrain` or `python -m pip uninstall productbrain` in the original environment. Database and browser storage are separate from package files.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Cannot open the browser | Keep the terminal server running. Try `serve --port 8001` if the default port is occupied. |
| Old or missing frontend | Install the wheel or run the frontend build from a source checkout. |
| Empty workbench | Check the `--db` path. Seed a separate synthetic database to try the demo. |
| MiniLM unavailable | Check the optional extras, pinned files, environment variable and migration state. Use another local retrieval method while fixing setup. |
| Answer unavailable | Check the server environment and consent. Evidence is available locally. |
| Proposal rejected | Correct scope, snapshot hashes, line spans or dependencies and validate again. |
