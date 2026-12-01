# ProductBrain v0.0.2 candidate · Canonical Knowledge Foundations

The development candidate adds a [canonical vocabulary](KNOWLEDGE_VOCABULARY.md), [typed attributes](KNOWLEDGE_ATTRIBUTES.md), [relationship semantics](RELATIONSHIP_SEMANTICS.md), [temporal helpers](TEMPORAL_SEMANTICS.md) and [exact evidence references](EVIDENCE_REFERENCES.md). It combines these through [standalone v2 validation](PROPOSAL_V2.md), [recoverable migrations](KNOWLEDGE_PROJECTION.md) and [interactive terminal review](REVIEWED_V2.md). The package still reports 0.0.1 until release approval.

## Disposable walkthrough

Set `repo` to an absolute path to the tracked checkout. Use the installed executable and keep the database and backups inside the new directory. The sample contains synthetic Relay development material.

```sh
repo="$(pwd)"
demo="$(mktemp -d)"
cd "$demo"
db="$demo/relay.sqlite3"
proposal="$repo/contracts/examples/proposal-v2-minimal.json"
productbrain --db "$db" seed
productbrain --db "$db" timeline
productbrain --db "$db" migrate --backup "$demo/before-migration.sqlite3"
python -c 'from pathlib import Path; from productbrain.proposal_v2 import validate; import json,sys; print(json.dumps(validate(Path(sys.argv[1]).read_bytes())))' "$proposal"
productbrain --db "$db" graph review-v2 "$proposal" --create-product
```

Record a version ID from the initial timeline. The migration reports 1, 2 and 3 on a seeded pre-ledger database. Standalone validation reports valid. Review displays the workspace path and product, exact proposal digest, items and dependencies. Enter `source-D030 evidence-D030 entity-operator-interview` as accepted IDs, leave rejects blank, and type `APPLY`. The CLI writes the observation, source and exact reference together. Other confirmation text, EOF and Ctrl+C cancel the review before knowledge is applied.

```sh
productbrain --db "$db" graph receipt-v2 "$proposal" --accept source-D030 evidence-D030 entity-operator-interview
productbrain --db "$db" update
productbrain --db "$db" migrate --backup "$demo/unused.sqlite3"
python -c 'from productbrain.migrations import restore; import sys; print(restore(*sys.argv[1:]))' "$db" "$demo/restored.sqlite3"
productbrain --db "$demo/restored.sqlite3" graph receipt-v2 "$proposal" --accept source-D030 evidence-D030 entity-operator-interview
```

The two receipts agree and neither advances generation. The legacy update marks the projection stale. The repeated migration reports stale with no new migration or backup. A successful fresh v2 preview refreshes derived legacy rows under lock and preserves native data. Native data and its exact passage/revision links are verified internally by the regression suite; no public native browsing command is advertised. The restored workspace has a fresh preview incarnation, so pre-restore authority cannot apply changes. The existing `source VERSION` command resolves original legacy versions on both files. A restore from the earlier `before-migration.sqlite3` cannot recover a receipt committed later. Mixed reset refuses before deleting anything.

The controlled end-to-end regression is `python -m unittest discover -s tests -p test_review_v2.py -v` from a tracked checkout. It covers adopted legacy evidence, a subsequent legacy write, projection refresh, mixed reset refusal, and obsolete preview rejection. It uses temporary files throughout.

## What remains separate

Web Graph Updates, HTTP proposal application and the bundled Agent Skill use v1. The workbench continues legacy browsing and retrieval. Canonical helpers do not execute scoped temporal decisions in production. No representative-scale, decision intelligence, prioritization or comparative Markdown benefit is established. Competing-policy authority, correlated exclusions, withdrawal timing, independent UX/graph review, physical-device and screen-reader checks, and live Answer verification remain open. Local terminal review is an operating convention rather than authenticated identity.

MiniLM remains optional. To execute the real-model regression, install the semantic extra and set `PRODUCTBRAIN_EMBEDDINGS_DIR` to the pinned, hash-verified tokenizer and ONNX snapshot described in [installation](INSTALL.md). Then run `python -m unittest discover -s tests -p test_semantic.py -v`. No model download is needed for the remaining local suite.

PB-012 should measure projection storage growth and refresh latency separately from native-write cost, benchmark indexed identity lookups by product, and compare legacy retrieval with the original fixture baseline. No representative dataset or optimization is included in this checkpoint.
