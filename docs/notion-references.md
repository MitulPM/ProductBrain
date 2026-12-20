# Exact Notion references (PRB-071)

Baseline `999aac3`: the existing evidence reader and immutable local source store can open exact original bytes; PRB-066 provides the scoped read authority and normalized-record contract. There was no Notion-to-reference mapper on the baseline. This fixture-only increment composes those boundaries without adding a transport, Notion SDK, writer, account connection or credential.

The service provides the already authorized `Binding`, current `Grant`, explicit selected page and parent identity, and a bounded selection of direct block IDs. `capture` compares that selection with one fake provider snapshot. It validates the same connector authority, including product/workspace, provider account, resource, generation, expiry and allowed passage field. It never discovers additional pages, expands synced blocks or issues a child read. A moved page is unavailable on the old binding; nested/unavailable content and unsupported inline nodes leave generic coverage gaps. Forbidden child identities, names, counts, links and raw provider ordinal gaps are not disclosed. Selected accessible text remains in a dense relative ordering.

`Passage.reference` keys an immutable source/content revision with scope, exact block identity and ordered original text segments. Capture, source-edit and recording times stay separate: a Notion editing timestamp does not establish a policy's effective or approval time. Identical captures preserve their reference and normalized provider revision; changed content gets a new reference. The original CRLF bytes can be opened independently by exact locator after a newer capture. A denied, missing, corrupted or wrong-scope revision cannot fall back to the latest version. `provider_record` includes only metadata; the exact passage goes through the separate scoped reader. Connector callers must not label a partial capture complete.

Pause skips new capture while current authority can still read a retained exact citation. If the current grant is absent, expired or has been replaced, both capture and exact open fail closed. Persisting retention policy and rechecking authority at an actual Notion connector boundary remain integration work. Unsupported rich text is not silently dropped. Markup and references in permitted text are inert, and no external provider is touched. No ordinary user records migrate, and rollback removes this independent adapter.

Local disposable checks:

```sh
python -m unittest tests.test_notion_references tests.test_connector_contract tests.test_evidence_api
```

Checks cover the original and changed revision of one synthetic block; unchanged refs; bounded selected order; hidden child coverage with zero metadata leakage; omitted/synced/inaccessible children and moved-page rejection; immutable paused reopening with CRLF; and vault/credential-free source behavior. Installed Notion acquisition or Evidence Library focus return and an actual Notion grant remain unverified. The fixture never implies production sync, network authority, or evidence of customer outcomes.

## Sealed package replay

The offline pre-seed driver invokes `--draft-smoke-notion-references` only with the private synthetic marker. The generic sealed sidecar helper starts `--notion-references-fixture` with one fixed guard, clean environment, bounded summary, process deadline and no renderer IPC permission or stdin. It checks the already chosen original and corrected lines, stable refs, scope-safe relative order, withheld nested bytes/metadata, moved-page denial, paused local exact reread, revoked and stale locator denial. The replay does not create or use the ordinary owner workspace, query Notion, or produce a new portable file. The locally retained quote remains readable while paused and still authorized. Only Boolean fixture outcomes can leave the sealed replay.

Source CLI guard and summary tests are in `tests.test_notion_references_replay`. Installed Linux evidence requires a passing run of the packaged pre-seed script; no installed WebView focus or live connector is claimed by this test.
