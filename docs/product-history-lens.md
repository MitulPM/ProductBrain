# Product History lens (PRB-051)

The existing `History` store has effective time, recorded time, supersession within a cohort, and immutable exact revisions. The prior marked native fixture demonstrates these boundaries but only produces categorical acceptance data, not a user-authorized current/history route. This increment adds an internal scoped lens and an authored desktop component; no new storage schema, write, approval, automation, or release is included.

| Claim | Evidence |
| --- | --- |
| An older-effective memo recorded later cannot appear in an earlier recorded snapshot. Returning to authorized now retains the preferred revision if available. | Python lens tests and TypeScript selection model tests. |
| An unauthorized same-cohort correction cannot suppress a visible prior rule or consume the event-page budget. It also cannot be fetched by exact ID. | Existing history SQL now applies explicit authorization before the supersession CTE and before event ordering/cap; negative test at cap=1. Empty authorized set denies all. |
| Partial replacement and competing rules must remain distinct. | Synthetic pilot replacement excludes the prior on matched scope while General keeps the prior. Competing applicable rules remain side by side and an unknown end does not suppress the original. |
| Only the named recipient has a receipt within an eligible cutoff. | An explicit receipt is carried separately from the backdated document and import time. Missing receipt remains unknown. |
| Time lens can be disabled, but authorized immutable version addressing survives. | Dedicated exact lookup with allowed revision ID, exact product/feature/cohort and authoritative current recorded time. It cannot fall back to another version. |

The `HistoryLens` Python adapter takes a fixed authorized `HistoryScope` and explicit bounded allowed revisions from the already authorized workspace boundary. Renderer selections must not provide these grants. The owner adapter should re-derive the grant and authority epoch on every read, attach the authoritative matching scope to the response, and use the existing exact evidence reader for citation disclosure. Desktop scope includes workspace, product, feature, cohort and authority epoch; scope changes unmount data, requests abort, current and historical cutoffs must exactly match the authorized reply. Authoritative engine results remain required; renderer checks are defense-in-depth.

Chronology uses canonical UTC only, separately named effective and recorded controls, replacement/recorded event labels, previous exact revision and optional later correction results shown outside the historical snapshot. The component exposes no confirm, apply-policy or write callback. It will not be mounted until an actual owner-scoped history source is available. Read-only component and test-ready integration adapter are **not installed-route qualification**; legacy immutable lookup and native smoke are unchanged.

Local disposable checks:

```sh
python -m unittest tests.test_history_lens tests.test_history_clock tests.test_evidence_api
node --test desktop/tests/history-lens-model.test.mjs
```


## Marker-only installed replay

`--draft-smoke-history-lens-ui` requires the existing disposable native fixture marker and an acquired local workspace owner. It uses the existing `history_fixture` IPC operation (dictionary mode is refused outside this exact installed replay). Synthetic rows and actual CRLF evidence bytes are stored in a dedicated fixture SQLite database, not in the ordinary graph. The replay switches fixed synthetic grants, verifies authorization before any citation read, tests paired cutoffs and separately displayed later correction, returns to a preserved selection and exact source launcher focus, and tests selector-off exact fallback. The original string-mode native History smoke is unchanged.

The normal offline Linux driver now includes this marked replay. Local evidence is source-level/native fixture unit tests and a split production bundle; this document does not claim that the release artifact or WebView replay has passed until installed CI confirms it. No ordinary History route, live customer graph, or Confirm action is added.
