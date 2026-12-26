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

### Qualification efficiency trial (not acceptance evidence)

Native qualification is still the full configured gate. PB_NATIVE_PROFILE=1
records fixed timing, operation-count and aggregate runner observations without
including local data. PB_NATIVE_FAST_AX=1 is an independent opt-in comparison:
find operations reject unrelated roles/names before requesting visibility;
required keyboard paths avoid a redundant diagnostic focus walk, while still
locating the exact target afresh and requiring its actual focused state.
Optional paths retain their original diagnostic classification. Neither flag
changes assertions, terminal markers, deadlines, keyboard actions, or durable
journal fences. Only the same-repository integration preview opts in; the
actual develop gate retains the original search behavior.

The selection shadow compares exact Git parent/HEAD identities and the native
wrapper's literal marker registry. Its output is informational only, even for
documentation-only hints; no gate reads it. Unknown, mixed, added, removed
or unverified inputs remain full. The wrapper remains the authority, including
dynamic repeated marker checks, process exits and rollback. Dependency caching
is limited to npm's downloaded package cache keyed by the desktop lockfile;
npm ci, desktop tests, typecheck, native build and installed checks still
execute. Desktop tests/typecheck move before native prerequisites to fail early.
No installer, workspace, compiled output, credential or public artifact is
cached or published by these changes. No reduced native runtime has yet been
measured. Compare full-marker preview and actual develop timing on the same
candidate, record runner contention and actual failures, then reconsider
default enablement only after evidence supports it.

### Disposable host prerequisites observation

The restricted same-repository draft integration preview reports synthetic host
capabilities in an independent hosted job, without delaying or substituting for
the unchanged installed gate. The probe uses existing stock
bubblewrap and strace only. A dedicated disposable standard-runner draft job
can acquire the signed stock Ubuntu bubblewrap package from fixed official
Noble archives with the existing Ubuntu keyring and temporary APT lists; no
repository configuration or main native build prerequisite is changed. It
does not install strace or ProductBrain. Missing, refused,
inconclusive and timeout outcomes are recorded explicitly, not acceptance
markers. No probe runs on the actual merged develop gate or outside the
designated hosted context. The optional diagnostic step has a one-minute deadline.
Unexpected execution errors remain visible; completed negative observations
do not pretend to be a product failure or acceptance pass.

The isolated child sees one synthetic selected canary, not a synthetic sibling;
it receives a fixed private input through an inherited channel and must be in
distinct mount, PID, network, IPC and user namespaces. It mounts only the
stock checked shell and readlink executables plus individually checked runtime
libraries, not the runner home, workspace, sockets or credentials. This is not
an actual named recipient sandbox or complete OS isolation attestation.

A separate trace control follows exactly two synthetic processes and accounts
for a local Unix socketpair and a matching one-byte send/receive on its two
descriptors. It never opens an external network destination. Trace data stays
in a private temporary directory; only fixed booleans, bounded status names, expected event counts and a
fixed mismatch class are reported. Unexpected trace values remain private. It does not establish complete FD delegation, stock broker
routing, paid-agent/provider absence, traffic/attempt coverage, or actual
ProductBrain or agent behavior.

Do not use this diagnostic to skip or narrow any existing gate, issue ordinary
agent authority, close PRB-010/012 or first-launch XREGs, or claim full host
qualification. Unit tests exercise guards and synthetic parser records only.

#### Follow-up diagnostic boundary (hosted preview v2)

Hosted diagnostic run 51996890939 observed an unavailable namespace tool.
The subsequent signed-package diagnostic (job 160780854587) acquired Ubuntu
bubblewrap 0.9.0-1ubuntu0.3, but its namespace control was refused. Treat the
refusal as a capability hold; do not modify AppArmor, enable namespaces, change
the host policy, or substitute an unrestricted recipient.

The subsequent trace control had two naturally exited process files, two
successful execs and one spawn, but did not recognize the first socket event.
The upstream strace v6.8 socketpair decoder uses a two-element array printer;
that printer also abbreviates arrays at the configured string limit. The old
zero limit therefore cannot reliably preserve the FD pair. Set the synthetic
probe's limit to two and require both full descriptors and the exact fixed
one-byte canary. An abbreviated pair, unknown call, mismatched descriptor or
different payload is still a refusal. No trace text, FD or identity is printed.
The diagnosis is source-supported; the exact previously rejected wire record
was not obtained. The repaired trace has not yet been observed on the runner.

References: [strace 6.8 socket decoder](https://github.com/strace/strace/blob/v6.8/src/net.c),
[strace 6.8 array formatter](https://raw.githubusercontent.com/strace/strace/v6.8/src/util.c).

#### Landlock as an additional defensive layer, not replacement isolation

The [Linux Landlock ABI](https://docs.kernel.org/userspace-api/landlock.html)
allows a process to restrict itself without privilege or system-policy
changes. It could deny filesystem access outside a precise read-only synthetic
allowlist. It cannot alone establish the complete ordinary recipient contract.
TCP restrictions begin at ABI 4, device IOCTL restrictions at ABI 5,
abstract Unix socket and signal scopes at ABI 6, pathname Unix resolution
at ABI 9, and UDP restrictions at ABI 10. Earlier kernels must not silently
drop these required protections. Inherited descriptors, special filesystems,
and IPC mechanisms outside the handled actions need separate protection.
The actual hosted ABI is unknown. Neither an advertised ABI nor the existing
no-model scoped Codex read proves this broader boundary.

A future capability-only trial may query the actual ABI and use a new,
single-threaded, unprivileged disposable child to apply self-restriction before
processing any data. It must close everything except dedicated private pipes,
be non-dumpable, set no-new-privileges, and prohibit unreviewed execution or
further children. A distinct, reviewed default-deny syscall boundary is
required to deny non-permitted IPC/network/other kernel operations; do not
replace it with a list of known provider endpoints. No runtime permission
change to the host is necessary or permitted.

Qualification should be a separate bounded standard-runner job (30 seconds
for the restricted synthetic control), and require: a known accessible
synthetic selected canary before and after restriction, an initially accessible
synthetic sibling denied after restriction, immutable canary bytes, exact
private pipe round-trip, and harmless refusal of synthetic local socket/IPC
creation. Verify natural child exit, exact process incarnation, all temporary
resources removed, and positive controls preceding refusal. Report only fixed
booleans, ABI, sanitized failure category, and duration. Do not access real
credentials, data, host sessions, or external network destinations. An absent
or incomplete control remains held. Even a positive restricted-child
result does not establish ordinary Codex/Claude harness compatibility,
owner-recipient binding, ongoing revocable authority, or complete
loss-accounted delegated traffic. Those are separate required qualifications.

Because no independently qualified syscall boundary or managed-harness
contract exists yet, no Landlock implementation, recipient grant, or
acceptance change accompanies the trace correction. The current native gate
and current host refusal remain authoritative.
