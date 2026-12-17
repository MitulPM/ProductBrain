# Loopback API

Interface versions describe JSON contracts independently of the application version. Read the [machine-readable contracts](../contracts/) and [proposal schema](../skills/productbrain-graph/references/graph-proposal.schema.json). The workbench uses loopback and validates the request origin for local writes. V2 proposal validation and reviewed application are available through the [CLI](REVIEWED_V2.md). Proposal routes reject v2 inputs.

| Method and path | Request and response |
|---|---|
| GET `/api/v1/history`, `/api/v1/graph` | Records and provenance summaries. |
| GET `/api/v1/sources/{version}` | Immutable version and stored text. Missing versions return 404. |
| GET `/api/v1/jobs` | Proposal receipts. |
| GET `/api/v2/graph`, `/api/v2/timeline` | Scoped graph or events. Accept effective and recorded cutoffs; Graph also accepts `q`, `type`, `relationship`, `status`, `focus`, `hops`, `limit`, `offset`. |
| GET `/api/v4/models` | Provider and semantic availability. |
| POST `/api/v1/import` | `{"records":[…]}` returns `status`, counts and per-record errors. |
| POST `/api/v1/context`, `/api/v4/context` | Question, retrieval mode, optional cutoffs and source scope. Returns evidence and context; V4 supports learned semantic retrieval. |
| POST `/api/v4/answer` | Question, mode, explicit consent, fallback preference, retrieval options and bounded conversation context. Returns evidence and an Answer or fallback. |
| POST `/api/v1/jobs/{preview,apply}`, `/api/v4/proposals/{validate,preview,apply}` | V1 proposal envelope. Apply requires accepted IDs and accepts rejected IDs. Returns validation, preview or receipt. |
| POST `/api/{v1,v2,v4}/evaluation` | Empty JSON object. V1 returns a summary, V2 adds case evidence, V4 adds a run ID. |

```sh
curl -fsS http://127.0.0.1:8000/api/v4/context \
  -H 'Content-Type: application/json' \
  --data '{"question":"Why did we defer social login?","mode":"temporal_graph","as_of":"2026-03-31"}'
```

V4 errors use an `error` object with `code` and `message`, and may include details. Validation and conflicting review can return 422 and 409 respectively. V1 proposal validation may report `status: error` in an HTTP 200 response. Treat explicit error results as failures.


## Development workbench v5

PB-015 keeps existing v1/v4 proposal behavior. The React workbench uses scoped read routes at `GET /api/v5/workbench/knowledge/{workspace,resolve,history,revision,passage,source}`. Lookups require a persisted product and refuse stale projections. Revisions and evidence use bounded exclusive cursors. Native content is fetched one exact revision at a time.

The browser-only review protocol at `POST /api/v5/workbench/review/{inspect,start,prepare,apply,cancel,receipt}` binds exact file bytes and explicit selections to a local expiring review capability. It requires the workbench cookie and strict matching origin and request metadata. These are local interface routes. Existing public v1 routes and the Agent Skill remain compatible. [Authorization and limits](IDENTITY_REVIEW.md).

### Workbench source planning

`POST /api/v5/workbench/knowledge/source-plan` accepts a strict JSON object with an explicit product and incoming UTF-8 content. Supply a logical source ID and immutable version ID for a comparison. The endpoint uses the normal loopback origin check and performs one read-only workspace snapshot. A 409 response identifies an unavailable canonical lookup boundary. The result is planning evidence and carries no proposal approval. See [the source planner contract](SOURCE_UPDATE_PLANNING.md) for limits, manifest digests and recorded views.
