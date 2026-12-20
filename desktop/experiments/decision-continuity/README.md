# PRB-084: Decision workspace continuity

Baseline: `bd5ddbd`. The actual read-first editor and evidence reader rendered with fixture-only native replies in Chromium 158.0.8127.0. No real workspace, policy, provider, database, or installed Tauri application was used.

## Defect and correction

Returning from a pinned citation focused the generic **Inspect evidence** button, not the **Open source** button just used. On the 375 px touch viewport the shorter reader clamped scrolling and the workspace returned 446 px above where the user left it (Y 630 to 184), even with reduced motion.

The evidence entry now captures its exact opener and scroll frame. It restores the previous reading position in a layout effect before paint, then focuses the opener. The generic inspector can still return to the active draft field. If the preferred field disappears, the fallback is a connected visible opener, then the general inspector. The reader never moves or animates an active quote. It opens immediately, with the existing CSS color-only transition (90 ms normal, 0 ms reduced). Motion is not installed and was not added because these measured failures were focus and scroll restoration bugs, not an animation gap.

## Checks

Desktop 1040×900 keyboard and mobile 375×800 touch, each in normal and reduced motion. The common sequence opens and pins an exact citation, reopens it, returns, edits one outcome, sees a simulated save failure, retains the local copy, cancels the edit and switches cases. It asserts availability of each action when needed, exact saved billing/editor protections, no horizontal overflow, stable quote transform, and focus on the original inline edit button after cancellation.

| Chromium input / preference | Baseline return focus | Baseline scroll Y | Corrected return focus | Corrected scroll Y | Button color transition |
|---|---|---:|---|---:|---:|
| Desktop keyboard, normal | Inspect evidence | 0 → 0 | Open source | 169 → 169 | 90 ms |
| Desktop keyboard, reduced | Inspect evidence | 0 → 0 | Open source | 169 → 169 | 0 ms |
| Mobile touch, normal | Inspect evidence | 630 → 184 | Open source | 525 → 525 | 90 ms |
| Mobile touch, reduced | Inspect evidence | 630 → 184 | Open source | 525 → 525 | 0 ms |

Interpret the change **within** each route, not the absolute initial scroll position across builds. All corrected runs had identical action sequences, no page overflow, no quote transform or transition, unchanged exact protection wording, and the same failed-save recovery. The existing general inspector still returned to the active dirty field after inspecting evidence. See [baseline evidence](browser-before.json) and [corrected evidence](browser-after.json).

The checked-in before/after JSON files remain the historical PRB-084 result. The replay also supports the newer case-scoped temporary reference: it checks that the exact locator remains on its own case and that no excerpt is cached beside the draft.

The fake IPC returns immutable fixture evidence and a simulated unavailable save. This does not validate storage recovery on an installed app, native keyboard forwarding, assistive technology, or broader visual regressions. Installed replay is pending. Roll back by reverting the small return-frame helper and its two callers; the color-only/zero-duration CSS remains unchanged.

## Reproduce

Install the repository locked desktop dependencies. Provide a separate Playwright runner; this qualification used Playwright 1.66.1 and an isolated Chromium fallback binary (158.0.8127.0). No test dependency was included in the app manifest.

```sh
node desktop/experiments/decision-continuity/build.mjs /tmp/pb-decision-continuity
PRB084_PLAYWRIGHT=/absolute/scratch/node_modules/playwright/index.mjs \
  node desktop/experiments/decision-continuity/browser.mjs /tmp/pb-decision-continuity
```

For a separate browser binary, set `PRB084_CHROMIUM` and optionally pass a JSON array in `PRB084_CHROMIUM_ARGS`. Set `PRB084_CHARACTERIZE=1` only when recording the expected baseline failure without asserting the fix.
