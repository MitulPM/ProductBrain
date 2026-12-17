# Plan an incremental source update

Open an exact canonical source revision from its evidence in Graph or Sources. Choose **Compare update** and select the updated UTF-8 file. In the compatibility source reader, use **Versions** to find the same action. The chosen immutable revision is the baseline. You can open a different stored revision and compare from there.

The result identifies added, removed and modified line ranges and points to evidence attached to the exact baseline. Expand a passage to inspect its previous and incoming text. Open original evidence or follow a linked record to the canonical Graph inspector. Unchanged references appear separately from changed or uncertain support. If the bytes match, no reference scan is needed. Use **Cancel comparison** to discard the plan. Any mutation requires a separate proposal in [Graph Updates](WORKBENCH.md).

## Identity and exactness

The product, logical source ID and immutable version ID identify the baseline. The incoming SHA-256 describes bytes. A path is a relative label from the caller's authorized manifest. Matching paths or bytes alone establish neither source identity nor revision ancestry. New unassociated input, changed input, byte-identical input and unavailable input have distinct outcomes. An unavailable file is grounds to investigate availability. A changed path on an explicitly associated source requires review.

The planner compares original UTF-8 bytes, including CRLF, LF and BOM. It uses one-based inclusive line ranges and deterministic line comparison. Repeated or apparently moved text can make correspondence uncertain. The planner retains the initial exact evidence ID, source version and quotation. A removed passage leaves its earlier citation resolvable. A changed passage can prompt review of support or of correction lineage. Authority and meaning remain review decisions.

A plan examines direct recorded evidence associations only. A claim or relationship link opens its canonical subject where available. An earlier recorded cutoff excludes later sources and attached knowledge. For a historical reference the planner requires an eligible recorded knowledge association, since an evidence row carries no independent recorded timestamp. Temporal interpretation and transitive consequences require separate investigation.

## Local CLI

```sh
productbrain --db workspace.sqlite3 source-plan compare.json
```

```json
{
  "product": "relay",
  "source_id": "D030",
  "version_id": "D030",
  "path": "development/sources/d030-late-arriving-operator-interview.md",
  "content": "Explicitly authorized UTF-8 snapshot text",
  "terms": ["Operator interview"]
}
```

Optional fields include `sha256` for the incoming manifest digest, `recorded_cutoff` for an ISO day or timezone-aware instant, and `expected` for the previous plan's exact workspace, incarnation, generation and product context. Send `content: null` with an exact baseline to describe an unavailable snapshot. To describe a new unassociated source, send an authorized relative `path` and content without baseline IDs. Persisting a plan or reusing its context provides no review authority. Explicit terms reuse bounded canonical identity resolution and retain its ambiguity and limit markers. Candidate selection implies no identity decision.

Enumerate authorized files in the calling process. Obtain explicit consent for the root, verify resolved paths and exclude secrets before constructing requests. Use one request per manifest entry, group frontend or agent work by product, and review a bounded batch before moving to the next. Reuse the returned context to detect intervening workspace updates across calls. The CLI and browser route only consume supplied content and never walk or access paths named in a request.

## Limits and measurement

Each request has a 2 MB JSON envelope and a 256,000-byte snapshot limit. Comparison stops at 10,000 lines or two million line pairs in the unmatched span. At most 100 changes, 800 characters per excerpt side, 64 evidence rows and 128 evidence associations are returned or checked. Supplying up to three optional terms retrieves up to five candidates per term. Missing inputs, incomplete comparisons and uncertain correspondence stay explicit. Existing projection freshness is verified within the same read-only SQLite snapshot used for planning. No schema migration is introduced.

Run the warmed local benchmark against a disposable verified PB-012 fixture with one reviewed Relay source.

```sh
python -m benchmarks.scale.source_plan reference .local/source-plan-reference.json
```

The runner preserves raw samples, sampled RSS, serialized sizes, query plans and workload manifests. Use `startup` or `larger` for a broader workspace background. The comparison source retains the same direct links in each tier. The benchmark characterizes source and impact scaling separately from a future multi-hop workload.
