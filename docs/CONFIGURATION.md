# Configuration, data and privacy

| Setting | Meaning |
|---|---|
| `--db PATH` | SQLite file, relative to the current directory if relative. Default `productbrain.sqlite3`. |
| `serve --port PORT` | Loopback HTTP service, default 8000. |
| `serve --legacy` | Serve the bundled native compatibility UI. |
| `serve --workbench` | On the rebuild branch, launch the previous React evidence workbench explicitly. Plain `serve` opens Decision Lab on this branch. |
| `PRODUCTBRAIN_EMBEDDINGS_DIR` | Optional pinned MiniLM assets for semantic retrieval. |
| `PRODUCTBRAIN_OPENAI_API_KEY`, `PRODUCTBRAIN_OPENAI_MODEL` | Optional server-only Answer configuration. See [setup](ANSWER_PROVIDER.md). |

Settings persist browser-local workspace, retrieval, graph and motion preferences. Conversation history is browser-local and partitioned by workspace name. The SQLite store holds imported content, revisions, graph evidence, receipts and optional embedding cache. Treat both stores as private and keep the server on loopback. Stop the server before copying a database for backup, or use SQLite backup tooling.

Delete a conversation through its menu. Clearing ProductBrain site data removes this browser's conversations and preferences. To dispose of a workspace, stop the server and remove the specific SQLite database and its sidecars after confirming the path. Neither action removes the other store.

External agents require explicit filesystem authorization. The server accepts proposal snapshots and relative labels. It does not read those paths itself. External Answer requests send the question, selected excerpts and up to three prior questions only when consent is given. Configuration and retry guidance are in [installation](INSTALL.md).
