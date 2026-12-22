# Development

The first generation is frozen in Git history and published release tags. Production development starts from the new repository foundation, with no inherited application tree or dependency graph.

## Branches

- `main`: reviewed public state. Production cutover is a pull request, not a direct push.
- `develop`: production integration after the foundation is ready.
- `feat/<slice>`, `fix/<behavior>`, `docs/<topic>`: short-lived branches that target production integration.
- `release/<version>`: create only when an approved release candidate needs it. Existing Git tags identify earlier releases.

Historical branches are not active development targets. Refer to immutable commits or published tags when discussing old behavior. Do not infer compatibility of a new runtime from the previous release.

For changes affecting desktop native build inputs, the Linux desktop workflow
runs on matching pull requests (including drafts and subsequent updates), on
`develop`, `main` and `release/**` branch pushes, and on tag pushes. Topic branch
pushes alone do not start another copy of the Linux job. Open a draft PR
against the intended integration base when native verification is needed;
its exact preview and the actual merged `develop` commit remain separate
verification gates. The repository quality workflow still checks pushes and
pull requests. A skipped topic-push workflow is not an installed test result;
main, release and tag jobs retain their existing qualification behavior and
do not grant permission to publish.

## Checks and dependencies

Run `python -m unittest discover -s tests -v` and `python scripts/check_repository.py`. No package installation is needed for the repository foundation. Add runtime manifests and lockfiles only with an implemented slice. Commit matching lockfiles, document versions and licenses, and run offline or fixture-based verification where applicable. Never commit build output, private plans or local data.

### Joined installed implementation-packet qualification (hosted Linux only)

The disposable desktop verifier can opt into
`PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE=1` alongside the ordinary baseline GUI,
Codex chain and Build chain flags. It requires the pinned stable Codex 0.172.0
executable and the private X11/DBus runner inside a fresh offline network
namespace. The joined pass marker is
`PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_CODEX_BUILD_PASS`; the verifier
requires it when opted in.

The packet is re-resolved through the same authenticated packaged owner after
cold recovery, using the UI-visible baseline and typed check receipts plus the
single selected citation. A separate test selection binds exact packet bytes,
purpose, one managed local receiver and short expiry. Wrong reference,
unrelated same-UID peer, and expired selection return no packet. The draft,
baseline, check receipt and ensuing independent canary flow remain unchanged.

This verifies scripted native tool use on the disposable installed profile.
It adds no production grant, host launch, account, model call, deployment, or
external transfer. Managed ancestry is not recipient-account, project,
thread or hostile-same-UID isolation. The standalone qualification tests
changed-receipt denial without mutating this joined scenario.
