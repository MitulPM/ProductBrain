# Integrated Linux native qualification

This development check is not a signed installer, release, or founder trial.

- The normal offline installed regression and pinned package rollback still run. The verifier logs the actual candidate Debian filename, package, version, architecture, and SHA-256 before testing it. It does not upload or publish the installer. An internally supplied package must match the reviewed CI checksum before installation. On a compatible disposable Ubuntu 24.04 Linux x86-64 system only: inspect with `dpkg-deb -f ./candidate.deb Package Version Architecture` and `sha256sum ./candidate.deb`, then install with `sudo apt install ./candidate.deb`. This development installation command is not an endorsement of use on a production machine.
- On `develop` pushes and pull requests targeting `develop` that trigger the Linux desktop workflow, the separate ordinary GUI check opens the installed app with no product marker in a clean offline profile. An authenticated private Xvfb server and Openbox provide real window activation; named accessibility objects only observe state, never click, focus, type, or edit. The X11 driver uses Tab/Enter and fixed benign keystrokes in the exact foreground app, confirms unsaved state, saves, quits, reopens, checks exact values, enters saved case review, and tests Escape focus return. Missing host input capability is explicitly `UNVERIFIED`, not a pass. A traversable native focus path with a wrong result fails separately from conventional rollback.
- The actual pinned Codex CLI is provisioned on `develop` pushes that trigger the Linux desktop workflow. Its installed protocol check uses an offline disposable synthetic product, single scoped project and explicitly staged fixture-only read grants; no real account or host model turn. An actual executable and a scoped MCP read or denial are not proof of the complete agent workflow, ordinary owner grant issuance, receipt adjudication, build-specific evidence admission, or human validation. The common installed Claude-shaped bridge remains a simulation, not Claude Code qualification.
- Even an ordinary GUI pass covers only one Linux WebKitGTK/X11 keyboard-driven path with synthetic data. It does not cover human/physical keyboard, touch, spoken screen reader output, provider/agent turn, exact evidence attachment, or the complete workflow. Do not stage a founder trial on this result alone.

The previous managed-host attempt saw the app enter its unsaved state after typing, while the accessible lookup for the named title control did not resolve. That verifies native input reached the application, not that exact content or the saved workflow passed. The working-copy controls now explicitly associate each visible standalone label with its stable control ID and accessible name. Chromium checks label and focus stability through real keyboard typing and saves through disposable SQLite; this does not establish WebKitGTK behavior. The native check still requires the exact characters, from the originally named and still-focused visible editable object in the same accessibility document. If only that same object remains addressable, a lost accessible name is reported separately, not treated as accessibility success; no other node or interface substitutes for that field.
- **Fast evidence-change loop:** from the repository root, run `python -m unittest discover -s tests -p 'test_retained_discovery_evidence.py' -v`, then the existing `test_discovery_api.py` and `test_evidence*.py` discovery patterns, `npm --prefix desktop run typecheck`, and `git diff --check`. Use test discovery, not package-qualified test names: repository tests can import peer helpers from the discovery path. These local results are not native verification.
- **Native gate:** queue the checked change once, record the exact head and merge preview, and advance a separate task while CI builds. Before integration, verify the checkout and emitted marker in the successful job log, plus standard rollback. Re-run only when the input tree or test infrastructure changed, or when an identified transient failure needs a retry. A browser executable reported by `command -v` can still be a broken wrapper; check `--version` before preparing browser replays.
- **Retained discovery replay:** `PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_OWNER_PASS` is the packaged local owner proof of explicit keep, exact bytes, replay, discard, and restart. `PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_UI_PASS` additionally exercises normal keyboard navigation to Product and Evidence, opening the retained source and restoring focus. The native folder picker, real customer sources and knowledge approval from discovered material are not qualified by this replay.

## Reading a running native CI job

When the log says `Timing: parallel native GUI lanes started`, the
ordinary, legacy and discovery checks run in separate private profiles.
The verifier buffers each lane's output until it joins the processes.
A quiet log is not, by itself, evidence of a hang or a pass.

1. Open the exact Linux desktop workflow run and confirm the checkout
   matches the PR merge preview (or the actual integrated commit).
2. Check that the installer build completed and the installed-app and
   rollback step is running. Do not retry a healthy run merely because
   its output is buffered. Each lane has a watchdog.
3. On completion, inspect the required terminal markers, all three GUI
   lane exit statuses, the desktop test summary and the pinned rollback
   result. A green job with an omitted required lane is not proof.
4. After a verified draft merges into `develop`, check the actual
   integrated commit and its own qualification before recording product
   acceptance.

See [Development](development.md) for branch and repository-quality
checks. These are installed synthetic checks, not evidence of customer
adoption or authorization to release.
