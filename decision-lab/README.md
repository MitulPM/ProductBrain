# ProductBrain Decision Lab

Open `decision-lab/index.html` directly in a browser. This development
entry runs offline and does not need the legacy server, a database, an account
or a provider. It is not yet included in the Python package.

The existing `productbrain serve` and `productbrain serve --legacy` commands
and their URLs are unchanged. For side-by-side development, give the workbench
a disposable database with `productbrain --db /path/to/scratch.sqlite3 serve --legacy`.
Decision Lab never reads that file.
