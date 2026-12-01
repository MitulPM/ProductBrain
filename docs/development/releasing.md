# Git and release discipline

1. Start from the approved scope and current baseline. Use a topic branch for a bounded set of changes.
2. Complete the applicable local checks, read the actual diff and update documentation. Use a meaningful commit message and real references.
3. Push only when authorized and open or update a PR when appropriate. Verify the remote commit SHA and PR URL. Read actual CI results, repair failures and obtain the applicable review.
4. For a release, check the intended history for sensitive material and verify a clean checkout, installed CLI and frontend, and artifact checksums. Confirm version, destination, license and artifacts with the owner before publication. After publication verify remote refs, release assets, public installation and skill discovery.

Proposed branch policy: keep `main` reviewable through PRs, require passing checks and an independent reviewer for changes that affect citations, approvals, migrations or release behavior when a reviewer is available. A solo maintainer can document self-review and unresolved external verification. Rulesets, required reviewers and other remote settings need owner approval before activation.

Use ordinary Git operations. Force-push, history rewriting, destructive Git operations and changes to live data require specific authorization. If a secret has entered history, stop publication, notify the owner privately and follow [Security](../../SECURITY.md). Keep different kinds of verification separate in release claims.
