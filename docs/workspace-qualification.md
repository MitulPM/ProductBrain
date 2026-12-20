# Private installed workspace qualification (PRB-045)

**Status: replay prepared; not milestone acceptance.** Baseline: `23f7482`. Separately run against the exact signed-off internal Linux package; record source/tree and installed package digest alongside the runner output. This change does not switch defaults, release a build, or add a provider integration.

## Bounded replay against packaged assets

`scripts/smoke_linux_qualification.py` runs a cold app and a process restart in one new, disposable XDG profile. Both test commands require the same native marker as the other isolated installed checks. The app runs actual onboarding, native workspace, owner draft storage, settings and exact Evidence operations; it does not replace these destinations with mock routes. Only the user-entered draft and explicitly attached Markdown bytes are synthetic. Return markers contain booleans and timing, not draft contents, paths, or source text.

Use the existing offline D-Bus/Xvfb test envelope in `scripts/verify_desktop_linux.sh` with this standalone invocation to avoid extending the normal suite's timeout:

```sh
sudo unshare --net -- sudo -u "$USER" env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  dbus-run-session -- xvfb-run -a python3 scripts/smoke_linux_qualification.py /usr/bin/productbrain
```

The standalone runner does not disable host networking on its own. The native-ready measurement starts before GUI argument parsing and ends after engine probe in setup; renderer-ready and draft-ready measurements use the independent WebView navigation clock. Process wall time includes the entire test phase. Fresh app data is not a cold OS cache or a slow-disk experiment.

## Private route matrix

| Route / condition | Required observation | Evidence status |
| --- | --- | --- |
| New product / Home | Open local product with no source or account. Initial case remains undecided. | Installed replay prepared; not run. |
| Draft edit | Unsaved edits leave native revision unchanged. An explicit Save creates one draft revision, not policy approval. The same case, condition and outcome reopen after restart. | Installed replay prepared; not run. These are draft lifecycle observations, not four review dispositions. |
| Product | Owner Product destination resolves; absent approved records are not invented. | Installed replay prepared; not run. Existing PRB-039's large data example is a separate synthetic adapter. |
| Evidence | Open actual Evidence destination, attach source through native reader, and read only the exact selected CRLF-terminated line. | Installed replay prepared; not run. |
| Settings | Open Settings and restore launcher focus on Escape. This uses the existing Settings boundary, independent of later 044 form content. | Installed replay prepared; not run. No settings are changed. |
| Home return | Back twice restores the same previously focused outcome field and unsaved text. | Installed replay prepared; not run. |
| Reduced viewport | Resize native window to 390×520; scroll to, focus, hit-test and use Save. | Installed replay prepared; not run. This is not an actual virtual keyboard or touchscreen test. |
| Notification → review | Chapter 29 requires scoped opt-in and authority; no live notification is generated in this replay. | Unverified. Existing `attention-home-ui` verifies grouped alerts, durable deferral and changed revision over a synthetic native fixture only; `material-review-ui` separately exercises explicitly selected change and leaving work open. Neither proves an integrated notification-to-review round trip. |
| Four case states | Chapter 29 offers approve selected, revise, defer and decline; UX-04 additionally separates proposed, protected and open outcomes from confirmed receipts. No cited chapter defines a canonical four-state case enum. | **Not qualified.** The four draft lifecycle moments do not count. Require an agreed semantic matrix and installed wiring for all relevant choices; do not treat leaving open as revision, decline, or approval. |
| Adverse and visual | No primary control hidden by real virtual keyboard; slow disk and offline host failure are distinguishable; inspect private full-page captures and focus-loss trace. | Partial only: reduced viewport and no external provider use in replay. Physical keyboard, disk fault, live host disconnection, full-page capture and visual critique pending. |

Chapter 29 distinction: saving selected text is an L1 local draft write; it neither approves a consequential change nor authorizes disclosure. Evidence attachment is the fixture operator's explicit narrow selection. No notification permission, approval UI action, provider credential, or remote destination is used. Existing compatibility workspace selection and earlier smoke paths remain unchanged; if the replay fails, retain its last step and preserve the compatibility path rather than treating instrumentation as product proof.
