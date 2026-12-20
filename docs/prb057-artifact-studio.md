# Artifact Studio · PRB-057

At 96b3cb0, context_packet assembles scoped, revision-bound canonical records and exposes a local
Markdown view; the material/investigation previews each expose one already-selected question.
Neither has a recipient switch, role-specific required fields or a separate reviewed public
projection. PRB-056 handoff audit/selection binding and PRB-058 typed check formats remain independent.

In this prototype the caller already owns an authorized scope and provides a typed, bounded
StudioSource plus reviewed public wording as a separate field. The renderer does not use the
private portable handoff manifest as external content and does not treat digest, role selection,
or an approved source outcome as a release grant. Unknowns and required constraints are literal;
if any lacks reviewed public wording, that external preview is blocked instead of silently
dropping or rewriting a limit. Public output omits private tool identities and source handles.
Coverage indicates only references carried in the visible output, not proof or source independence.

The eight core audiences are coding agent, engineering, design, QA, investor, support, leadership
and marketing. Chapter 28 also sketches optional research/founder variants, which are not part of
this eight-role slice. All previews are safe, literal text. There is no external model, telemetry,
save/send/export UI, or live recipient integration. Future real use requires a trusted distinct
recipient projection and the PRB-056 binding before adapting this renderer; do not pass raw records
or a private `inspect()` envelope as external output.

Review command: `node --test desktop/tests/artifact-studio.test.mjs`.
The checked-in goldens are for the same fictional guest decision and keep the no-seat and earlier-
invitation safeguards verbatim. Browser review uses `cd desktop && ./node_modules/.bin/vite --port 4173`
and `/tests/artifact-studio-fixture.html`; run `python -B tests/artifact-studio-browser.py` for the
1280/320px role and recipient replay. Browser and installed replay are pending if no scoped UI
renderer is available in the executor. The fixture is never mounted from the ordinary workspace.
Rollback: revert the isolated files; no state, authority, product data or outbound action was changed.

## Guarded native replay

The Linux smoke driver calls `--draft-smoke-artifact-studio-ui` before a workspace is seeded.
Both fixture probe and observation require the exact launch flag, a ready packaged desktop, and the
disposable marker. It uses one pinned fictional decision and does not open a workspace. The WebView
replay selects and focuses exact QA text, invalidates it on the move to investor, checks private
identifiers/quotes are absent while four safeguards stay present, blocks a recipient without a
reviewed projection, and returns focus to the original preview control with both selections intact.
Marker output reports booleans and an allowlisted phase only. No release/save/send capability is registered.
