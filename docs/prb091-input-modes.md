# PRB-091 · Input mode characterization (private)

Pinned source `0b94b79ec0ac739ffe2a7fe69c5218e01074c287`. The exact ZIP05 ledger lists PRB-085 and PRB-090 ahead of PRB-091; this independent browser characterization does not close those prerequisites or the qualification gate. Chapters 19/20/22/23/29/43/45 and PB-075/DL-091/DL-092/BP-041 distinguish source tests, offline interaction, signed installed behavior, migration compatibility, consented physical AT use, and actual user outcomes. No alternative, installation, host, authority or schema boundary is changed.

**Input/mode evidence.** Headless Linux Chromium, disposable Playwright context per case. Real browser rendering and synthesized keyboard and touch events; fixture assets are fulfilled from an isolated Vite build and all other requests aborted. 1280, 640 and 320 CSS-pixel widths test the same width constraint as 100%, 200% and 400% on a hypothetical 1280 CSS-pixel window. They do **not** exercise actual browser zoom, text-only zoom, OS magnification or WebKit. Forced colors and reduced motion run together at 390px with both media queries asserted. This tests the shown controls under these media modes, not every color/contrast or animation. Touch at 390px reports selected bounds and touch activation, not finger precision, gestures, physical hardware or screen reader. Focus data are actual DOM keyboard stops, not spoken output. All data, timestamps and evidence are fictional. An independent real AT and device trial remains mandatory.

| ZIP05 surface | Pinned entrance | This run / still open |
|---|---|---|
| UX-01 First launch | Ordinary `FirstLaunch` / `OnboardingFlow`, installer and offline sample | Not exercised. Native entry, no-provider/no-import, spoken and physical input open. |
| UX-02 Product discovery | Ordinary selected-folder onboarding/native discovery | Not exercised. OS file dialog, malformed files and retry navigation open. |
| UX-03 Home | Ordinary local workspace AttentionHome and DraftEditor | Not exercised. Group alert decision/defer and assistive announcement open. |
| UX-04 Product Diff | Marker-gated Signature Review; isolated fixed/adaptive comparison fixtures | Browser signature fixed review plus representative optional context/fixed comparison. Genuine two-session approval and installed Product Diff open. |
| UX-05 Investigation | Ordinary saved-case local preparation; conflict comparison demo marker | Not exercised. Actual job failure/recovery and approved workflow open. |
| UX-06 Product overview | Ordinary fallback ProductOverview | Not exercised. Same-name scoped switch and focus open. |
| UX-07 Product explorer | Ordinary scoped ProductExplorer and volume demo marker | Not exercised. Page two, touch/AT table and return open. |
| UX-08 Feature detail | Local scoped record when the adapter supplies it; guarded demo | Not exercised. Missing/conflicting exact evidence and scope return open. |
| UX-09 Decision workspace | Ordinary DraftEditor, read-first controls and classic fallback | Not exercised. Unsaved/stale edit/input failure and old-version navigation open. |
| UX-10 What if | Guarded private variant fixture, scoped engine; no ordinary authority adapter proven here | Not exercised. Keyboard/touch exit and acceptance immutability open. |
| UX-11 Relationships | Guarded graph and accessible ordered-list fixture | Not exercised. Screen-reader list/graph parity, touch and stable return open. |
| UX-12 Product history | Guarded History Lens and scoped engine; no ordinary route proven here | Browser exact version/read-denied/return with synthetic history. Backdated migration and installed audience/selection concerns open. |
| UX-13 Evidence library | Ordinary current-session scoped exact evidence reader/library | Not exercised. Failure on page two, timestamp continuity, touch and restoration open. |
| UX-14 Evidence reader | Ordinary exact revision and line route | Only signature fixture's own passage panel exercised; not native Evidence reader with unsaved draft or same-name originals. |
| UX-15 Measurements | Scoped comparison/component and guarded marker | Not exercised. Denominator/cohort, chart/table and real AT open. |
| UX-16 Build verification | Sealed offline replay, not an ordinary installed UI qualification | Not exercised. Build selection and evidence-qualified status open. |
| UX-17 Artifact Studio | Guarded audience preview; no real external release proven | Not exercised. QA→Investor privacy, keyboard and physical-device results open. |
| UX-18 Settings | Ordinary scoped workspace settings; connector/recovery options authority-dependent | Not exercised. Revocation timing/user feedback with keyboard, touch and AT open. |
| UX-19 Agent embed | Restricted local/recorded host fixture, no actual authorized embedded host route proven | Not exercised. Expired/forged host action, reload, real-host keyboard/AT open. |

### Replay

```sh
PRB091_PLAYWRIGHT=/absolute/path/playwright/index.mjs \
PRB091_CHROMIUM=/absolute/path/chromium \
node desktop/tests/input-modes-browser.mjs
```

Input data and browser harness are under `desktop/tests/`. The package's ordinary Vite build still uses its single `desktop/index.html`. All new snippets are test-only, use no native commands, and request no authority. No app version or stored format changes. Reverting these evidence paths leaves the product and all stored user data untouched.

### Observed result

Chromium 158.0.8127.0: **20/20** fixture runs passed (four representatives by five mode combinations); no tracked page-level overflow greater than 1 CSS px and no attempted out-of-fixture request recorded. Known matrix regions retain their own scrolling where applicable; this is not a universal clipping or contrast audit. The styled app baseline stylesheet was used in final captures. The 19 measured button activations in touch runs had bounding boxes at least 99×44 CSS px. The separately activated radio and exact-version text entry are not part of that button-size count; text entry was filled by the harness, not a software keyboard. TypeScript and all 16 existing focused model/render tests passed.

- Signature Diff: keyboard roving-radio selection reached earlier invitations; exact evidence opened and returned focus, stale policy hid the old preview, paid editors/no-seat protection remained, unresolved dependency was exposed, and renewed comparison returned no included proposal. This is a simulated revision change with no write or approved policy.
- History: unknown validity remained visible; a denied exact revision exposed an alert and opened no substitute; authorized exact revision and Back restored the expected control. No live reader or old-data import was exercised.
- Adaptive: inert source text gained no action, fixed protections survived the optional context being switched off, and return restored the launcher.
- Fixed matrix: expiry remained visible and fixed mode retained evidence, protection and return focus.

See `desktop/tests/results/prb091-input-modes.json` for the actual focus trace and target bounds. The first unstyled harness run was not accepted: its keyboard selector assumed a checked radio, but Product Diff intentionally starts without a choice, and default browser buttons did not reflect app styling. Only the test assumptions and style setup changed; no production defect or fix is inferred from that discarded run. The release gate remains open for untested surface contracts, native zoom, actual spoken output, physical input, installed builds, real-host behavior and human trials.
