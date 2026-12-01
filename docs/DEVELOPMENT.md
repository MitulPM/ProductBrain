# Development

Use Python 3.11+ and Node 24. Run the following in a clean source checkout:

```sh
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web run lint
npm --prefix web test
npm --prefix web run build
python -m unittest discover -s tests -v
python -m pip install build
python -m build
```

The production frontend build writes ignored assets under `productbrain/static/modern`. For frontend iteration, run `npm --prefix web run dev` alongside `python -m productbrain --db productbrain-demo.sqlite3 serve` on port 8000. Use a disposable seeded database for browser checks. Run the installed-app smoke outside the checkout using `scripts/verify_v5_install.py`.

The base suite needs no provider or model download. Provision MiniLM with [the optional setup](INSTALL.md#optional-minilm) to exercise learned embeddings. CI builds the frontend and installs both distributions. [Architecture](V5_ARCHITECTURE.md) describes the packages and [specifications](../specs/README.md) govern changes.

See [engineering standards](development/standards.md), [verification and enforcement](development/verification.md) and [Git and release discipline](development/releasing.md).
