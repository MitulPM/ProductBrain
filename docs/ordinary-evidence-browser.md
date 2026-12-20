# Ordinary Evidence in offline Chromium (private)

Pinned production tree: `19c81781a08de732326a12642b910bfb4072a318`. Node 24.24.0, Chromium 158.0.8127.0, Linux x86_64. Optional test only; no app source, route, dependency, storage format, or CI configuration changed.

```sh
PB_BROWSER_PLAYWRIGHT=/absolute/path/to/playwright/index.mjs \
PB_BROWSER_CHROMIUM=/absolute/path/to/chromium \
node desktop/tests/ordinary-evidence-browser.mjs
```

The test builds the ordinary Vite bundle, serves only its exact assets through Playwright interception, and loads the normal application with no fixture marker, URL mode, or test route. The browser substitutes the native launch envelope and routes allowed action callbacks to real Python `draft_api.action`, `evidence_api.action` and local unchecked-attention projection using private disposable SQLite. Unexpected native commands or asset requests fail the test; no provider, external agent, account or network access is used.

**Observed pass:** Open my product → save a meaningful condition once → Inspect evidence → attach Markdown and explicitly linked same-name correction using the ordinary file input → return to unchanged draft → reload → reopen original citation at line 2. The rendered text and the engine payload preserved UTF-8 and CRLF byte for byte. A missing exact revision returned the missing alert without opening another passage. The saved draft and receipt were identical before and after, and zero unexpected requests were recorded.

This qualifies browser UI + local storage integration, **not** a packaged Tauri desktop, native transport/authority, OS file chooser interaction (files are selected by Playwright), or human/product validation. The distinct ordinary owner IPC and installed-native gates remain in `ordinary-evidence-acceptance.md`.

## Optional saved-case review

Pinned candidate `e3948d78d406aeab0b26517cc4ed8afcf8870aae` (same engine bridge, now with scoped read-only saved-case checks). Append `--saved-case-review` to the command above. This runs only after the existing Evidence flow passes. Append `--saved-case-stale` to add the explicit disposable concurrency challenge; it performs a separate direct save outside the browser command path. An optional local path in `PB_BROWSER_CAPTURE` saves one synthetic review screenshot, never a pass condition.

On Chromium 158.0.8127.0, the combined run passed. No case was preselected. Exact rendering used a real scoped saved-case read, exact original source range preserving CRLF, and a second matching scoped saved-case read before showing both sides. Missing citation showed denial with no passage. Normal review left the one authored save and its receipt unchanged. In the separate optional transition an independent disposable test writer advanced the saved revision after a successful exact evidence read; the second case read returned `stale`, the UI exposed no quote, and it wrote nothing. Escape restored its launcher. Neither test exercises native transport or installed Tauri.

## Optional transfer from the ordinary Evidence reader

Pinned candidate `c4f17f61b948660ae46339043297c33396bcc2e8`. Append `--saved-case-transfer` to the replay command. Chromium 158.0.8127.0 passed: **Inspect evidence → open original exact lines → Compare with a saved case** carried only the original reference and line range. The old reader was closed, no case or quote carried through, and the handoff alone produced no backend call. Explicitly selecting the case and comparing caused a scoped saved case read, a new exact evidence read with the same immutable source ID and original CRLF, and a second scoped saved case read. Escape restored focus to Inspect evidence without showing the old reader. Both SQLite main files stayed byte-identical during inspection and comparison; the newly saved receipt and one browser-authored save were unchanged. This is ordinary browser + local storage evidence, not packaged native verification.
