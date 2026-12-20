# PRB-075 · Connector data flow and containment

At aa602ed the read-side provider slices have separate offline contracts and no production transport.
Selected files use a chosen local root; GitHub, PostHog, Linear and Notion use disposable exact snapshots.
The restartable core verifies grant/fence around a checkpoint. These are not a per-adapter view of
what would leave the device, who controls credentials, or what a revoke leaves behind.

`engine/python/connector_containment.py::settings_projection` exposes immutable fixture and future-contract
descriptions. **No provider is connected, live-qualified or checked against a deployed endpoint.** All remote
examples use reserved `.fixture.invalid` destinations as string tags only; no URL is opened. No credentials
exist in the fixture. Live credential ownership is a proposal: workspace owner approval and native vault
handling, never an agent, browser, export or diagnostic.

| Adapter | Synthetic outbound selector fields | Local retained projection | Still unverified live |
|---|---|---|---|
| Selected files | None. Existing selected file only. | Source ID, revision, plain excerpt | Installed OS permission isolation, backup retention and local deletion. No provider. |
| GitHub | Repository, workflow, commit, run, attempt, artifact | Build revision, conclusion, plain excerpt | Real host/tenant, exact scopes, redirects, retention. |
| PostHog | Project, saved report, segment, bounded window | Revision, numerator, denominator, window end | Region, selected report, quotas, query/retention and deletion. |
| Linear | Workspace, team, project, issue, revision | Revision, observed status, plain excerpt | Exact hierarchy permission, comment disclosure and deletion. |
| Notion | Workspace, page, block, revision | Revision and selected plain excerpt | Direct block permissions, inheritance, archive/deletion handling. |

The in-memory test capture records a destination and *field names* only. It admits exact granted read
envelopes in explicitly enabled fictional Connected mode; no request has payload credentials, unrestricted
queries, provider writes or agent forwards. Private/default and global-off modes produce no synthetic
captures. The split begin/finish makes a revoke reproducible while a fake read is pending: its late
payload is discarded with one categorical quarantine count, never copied or dated as a fresh observation.
Earlier permitted dated observations remain owner-scoped, and unrelated selected local work continues.

Turning off Connected revokes all fixture grants and does not resurrect them when the mode is turned
back on. Deletion is a separate explicit confirmed fixture action after revoke. It removes only the
named in-memory lane, never actual files, backups, or external copies. Actual external copies cannot
be recalled by this contract. The fixture manifest is not a production permission system or PII scanner.

Verification: `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests -p 'test_connector_containment.py'`.
The fixture runs all five profiles and checks quiet Private, exact destination and fields, no write/agent
forward, scope mismatch, late revoke, retained date, unrelated work, global-off, separate deletion and
unverified manifest status. These are in-process captures, **not** OS packet capture or native adapter
traffic. OS packet capture and installed UX-18 wiring are pending; no real app mode or connector is enabled.
Rollback: revert the four added files. No workspace data, timers, accounts or permissions are changed.

## Sealed packaged conformance

`--draft-smoke-connector-containment` runs before the workspace is opened. The existing bounded
runner requires the disposable marker and exact mode, verifies the bundled engine, and accepts
only the ten expected boolean flags. Engine tests reject extra or unguarded arguments and
run the fixture under an audit hook that rejects socket and subprocess operations. Nothing creates
a workspace; output has no host names, URLs, or packet-capture claim. This is still a fictional
in-memory envelope replay. A packaged/installed pass is separate from verified live provider
containment or OS packet capture.
