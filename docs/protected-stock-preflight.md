# Protected recipient stock preflight (optional, held)

This separate synthetic diagnostic does not run Codex, execute an agent tool,
issue a grant, connect to a provider or authorize product use. Production
`REVIEWED_*` guards remain unchanged. The same-job startup receipt proves only
observation of a pinned Codex startup outside this service.

`protected_recipient_stock_preflight.py` prepares the exact stock systemd argv
with a distinct unit `pb-protected-stock-preflight.service`, distinct root and
broker paths; its final executable is the diagnostic Python child, not Codex.
Its admission parser checks the exact existing startup receipt digest, source
candidate/tree, run/attempt, and pinned binary digest. No binary is launched.

Prerequisites before a real diagnostic may run (not implemented by this child):

1. The existing verified signed NIC-less guest controller authenticates the
   exact checkout source, binds the same-job startup receipt without crossing
   runner jobs, and confirms `stock_guest_guard()` (root, exact QEMU serial,
   loopback-only host network). No host fallback. The controller must create
   its own stock diagnostic root and socket only when absent, with the same
   immutable root layout, config and private writable scratch policies as the
   protected root. Copy only exact manifest-bound diagnostic/source helpers,
   not provider credentials or personal data. Do not enable production guards.
2. Install the exact child at `/opt/productbrain/stock_preflight.py`, its root
   and service helper modules, exact immutable `stock_admission.json` and
   `startup.json`. The child verifies fixed UID, path, admission and receipt;
   no arbitrary arguments. Create separate disposable private outer sentinels
   (selected/excluded DB and owner key) and unrelated listening Unix socket;
   verify all exist and pin their identities before starting, to avoid vacuous
   negatives. No protected workspace or real owner credential is used.
3. Controller binds the exact synthetic root, config, socket and mount backing
   identities. Independently observe the stock unit's invocation, PID/start
   time, cgroup, UID/groups/capabilities, distinct namespaces and exact mount
   inventory while alive; capture no arbitrary environment or file contents.
   Unknown mount, inherited FD or changed object holds the diagnostic, never
   filter inherited FDs. Child reports only fixed negative sentinel outcomes
   and exact receipt hash; this is not independent kernel proof by itself.
4. Normal child termination must be observed through pinned pidfd, exact unit
   invocation, empty cgroup, released socket and bounded teardown of exclusively
   owned pinned root. A forced stop or unknown cleanup state is held and the
   disposable guest disposed. No service name reuse or generic cleanup.

This commit deliberately stops at the child/argv/admission boundary: stock
root provisioning, same-job guest transport, independently pinned live service
and terminal receipt collection are not yet connected. It cannot generate a
positive stock or recipient receipt itself. No host/guest action was run.

## Independent stock-only actuator

The source guest workflow now optionally sends a separate exact tracked source
manifest with `PB_B1_STOCK_ACTUATOR=1`. It runs after the strict S3 fixture and
existing optional controls and cannot affect the S3 result. The new
`protected_stock_actuator.py` has its own fixed named unit and root/socket;
the signed guest controller first verifies QEMU serial, loopback-only guest,
and exact tracked source. Its out-of-root sentinels and foreign socket are
created positively, then the child attempts actual denied access, including
controller proc-root paths, IPv4/IPv6 socket creation and foreign AF_UNIX.
Parent independently pins the Python process, exact unit invocation, UID/GID/
capabilities, cgroup, distinct mount/network namespaces, exact mount inventory
and object pins, distinct scratch devices, FD set, normal child/pidfd terminal
state, inactive absent unit/cgroup and bounded exact root/socket cleanup.
Only one complete stock PASS marker and no HELD, after guest terminal and clean
serial, admits the optional stock observation receipt.

This is independent of Codex startup because the latter is sealed in a
different workflow job and must not be transferred as a same-job receipt.
Thus even a green stock-only run is **not named recipient, product,
Codex startup, grant, or model proof**. The previously hard-disabled recipient
routes remain untouched. If actual stock systemd refuses any mount, namespace,
FD or ownership proof, diagnostic stays held and the disposable guest is
disposed; no host fallback. Source-only tests do not qualify stock behavior.

## Same-job startup receipt to signed guest read-only media

A separately bounded optional step in the exact draft source guest job uses
the already reviewed pinned public Codex 0.172.0 package install, no install
scripts, and existing offline startup characterization with an empty environment
and isolated network namespace. It seals the actual startup receipt in the
same job, never transports credentials, and only reports startup observation.
The next strict source guest step retains its prior 19 minute cap; the job cap
increases by three minutes for this optional two-minute preparation. Failure
of preparation is held and does not change the original source fixture.

A separate read-only media creator reuses the exact pinned receipt/lock/binary
and tracked payload verification, while leaving the original protected root
transport gate disabled. It adds the exact npm lock bytes, binds their hash
and candidate/tree/run/attempt/manifest to the signed guest seed command, and
verifies the complete ISO byte readback. The signed source guest attaches the
ISO as read-only virtio block; its independent guest-only guard checks exact
labeled read-only device and mounts ro,nodev,nosuid,noexec, validates manifest,
startup receipt, lock identity and every artifact byte, then unmounts. No
binary is copied or invoked. A separate exact terminal COM1 receipt is bound
to the manifest and emitted only on a single pass after normal guest exit.
No positive transfer proof is asserted until actual hosted guest execution.

This closes the same-job transport preparation gap only. The stock actuator
and these artifact bytes remain separate observations: even if both pass they
are not a named recipient or actual MCP proof. Do not enable protected root,
service, supervisor, helper, terminal or production grant guards from either
diagnostic. The next live recipient step requires independently reviewed stock
unit results and a joined exact manifest-bound owner/service/peer/terminal
witness. No real account, model, agent launch or inherited FD workaround is added.

### Exact native binary bound correction

The official registry metadata for @openai/codex 0.172.0-linux-x64 and
SRI-verified official tarball identify the unique regular native ELF member
`package/vendor/x86_64-unknown-linux-musl/bin/codex`: **321,244,472 bytes**,
mode0755, SHA256
`ad83b94c093f0cdd8176a6bc8005a461bdf23a759863e157d40f562b8a9d664d`.
The compressed package archive is 174,429,086 bytes and unpacked package
449,349,826 bytes; neither is the member size. The original 256MiB **native**
member cap excluded this exact binary. The new cap is the exact member size,
not a broad arbitrary upper bound; exact binary size, digest, ELF architecture,
canonical file/path/descriptor/identity and exact platform SRI are required
before receipt/transport/readback. Shape-only tests use isolated synthetic
fixture pins and never qualify a real artifact. B1 startup checks the fixed
native size/digest and lock before launching the existing offline probe.

The ISO bound remains exact native bytes +2MiB for the existing bounded lock,
helper and manifest payload; unrelated packaged/GUI tar limits are unchanged.
Only one native byte object is retained in guest readback, alongside bounded
small payloads; source guest's existing 3GiB memory is unchanged. Actual
hosted transfer and terminal evidence still required; no Codex execution
inside the stock diagnostic or any named-recipient qualification is inferred.

### Stock numeric identity admission

The prior signed disposable stock service reached systemd's `EXIT_USER` (217)
without reaching child readiness. The pinned systemd v255 fixed-user path
requires NSS credentials for its numeric UID. The stock-only next diagnostic
preflights an absent fixed UID/GID, provisions one locked non-login identity
using the stock sysusers interface inside the authenticated NIC-less guest,
then verifies exact NSS, group, shadow-lock, and process absence before launch.
The disposable overlay is destroyed when the owned guest terminates. This is
not a real host account or ordinary recipient grant; no credential, model,
or product acceptance is inferred. Actual signed-guest qualification remains
required, including all prior isolation and terminal checks.

### Disabled immutable owner product-binding seam

The read-only same-job startup media manifest now includes the exact shared
`protected_mcp_wire.py` source; unchanged manifest hash/content verification
covers that addition in the next exact diagnostic. The separate future
**disabled** root preparation contract requires the exact same lock-bearing
media and supplied verified lock digest, plus canonical binding bytes and
binding SHA from a trusted reviewed owner/session admission. The root writes
only immutable root-owned `product-binding.json`; canonical admission records
its hash, admitted session ID, and exact wire module hash/size. The binding
contains only the exact product and opaque session ID, not owner keys, grant
tokens, receipt or evidence bytes.

Before eventual helper use, the fixed UID reader requires immutable
root-owned regular single-link 0444 files, canonical admission, descriptor
stability, exact wire module hash and exact binding SHA/session. No product is
accepted from tool arguments. Missing/forged/noncanonical/mismatched binding
or reference refuses before a socket is opened. The old literal-product
request remains explicitly source-only synthetic socketpair coverage; the
disabled real helper route always requires a verified binding and cannot
fall back to it. No root provisioning, service launch or production flags have
been enabled; actual controller transport from ordinary reviewed owner,
stock mount qualification and real named recipient remain outstanding.
