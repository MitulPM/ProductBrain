# PRB-098 · Release rehearsal, not a release

**Disposition: hold.** This rehearsal created and discarded only synthetic repositories and refs, under a new temporary directory. It used no real repository remotes, user branches, published refs, release service, signing keys, or installable files. Do not use the fixture tag, commit, hashes or package text as a real release candidate.

## Recorded replay

Test host: Linux x86-64, 2026-12-20 UTC. ProductBrain source context: `41067aa596a50753590c6b66d8a7978fbca544ab` / tree `d5575f58078fccb2e7e7fbe3510b89c664408565`. There previously was a Linux installer rollback rehearsal, but no single local release-ref rehearsal at this checkpoint. The added script takes no repository, ref, version, artifact or destination input and permits Git's file transport only.

```sh
python scripts/rehearse_release_local.py
python -m unittest discover -s tests -p test_release_rehearsal_local.py
```

The local bare fixture and fresh clones prove a linear fast-forward from one synthetic parent, independent checkout and fixture checks against the exact commit and tree, an annotated tag to that same commit, release-note presence, and verification of freshly fetched artifact bytes. The rollback uses a revert in the fresh clone, restores the exact prior tree and artifact bytes, and leaves both the candidate and prior tag intact in the synthetic remote before that remote is discarded.

| Exercise | Synthetic evidence only |
|---|---|
| Candidate commit / tree | `2d37113f6275b96347283634d06d4ed9b121eb09` / `2d11aa98f640a40a47f17b4ffb72a967fa0ecc26` |
| Candidate file SHA-256 | `f6c1a26e0e927f7f53b48314ddf715c7b2e8bf752aa828f0ff499fd08341a457` |
| Prior commit / tree | `0689c25254dbf0423b286951d22327112cf7d8a7` / `16e8073bdb459796ac8fda9d7ae4600f89a7bcbf` |
| Prior file SHA-256 | `b626122386b5641997a588c419751badead8fbf83f18dabf20ade421c78028bb` |
| Withheld before a synthetic change | Missing check, changed tree, reused version, wrong tag name, wrong tag target, lightweight tag, changed file bytes |
| Cleanup | Prior artifacts remained unchanged; the entire temporary remote and clones were removed |

These are reproducible local checks, not hosted CI, artifact download over HTTPS, signatures, or validation of an installer or migration. The separately guarded Linux rehearsal (`scripts/verify_desktop_linux.sh` and `scripts/rehearse_linux_install.py`) is the relevant earlier observed upgrade and rollback path; its previous package does not certify the next candidate. The signed clean-machine boot, sample→empty-product path, and no provider requests remain gates on the actual candidate. No full release candidate was certified on this pass.

## Actual release board (all unchecked here)

- [ ] Resolve the verified release target and existing versions without reserving a version or mutating tags. Pin the exact reviewed protected-line commit/tree, compatibility version, and an unused proposed tag. No candidate SHA or proposed release reservation was supplied for this rehearsal.
- [ ] Require all protected CI checks on that exact commit/tree, including installed Linux and any separately qualified platform. A missing check or changed tree invalidates the receipt; rerun rather than borrowing another run's result.
- [ ] Record exact wheel, sdist and authorized signed bundle hashes from isolated builds, clean-machine startup, notices/SBOM, compatibility and rollback. Reconcile [platform readiness](prb092-distribution-readiness.md). Inspect artifact contents and current tree for private material before any external visibility.
- [ ] Test the actual offline sample→exit→empty product journey and absence of provider requests. Rehearse a downgrade using a separately restored compatible workspace copy and verified previous installer, not a new database opened by an old binary. Keep original data and historical refs untouched.
- [ ] Prepare factual release notes, limitations and known support gaps. No customer or platform claims beyond measured evidence.
- [ ] Owner decision must explicitly name the repository, version, artifacts and channel before protected merge, tagging, distribution or publication. This local rehearsal is not that decision.
- [ ] After separately authorized publication, independently verify the real exact tag target, signature and release artifact URLs; download in a fresh environment and compare hashes. If a gate fails, withhold or escalate a forward correction, never silently retag.

Revert the script, tests and this record together to remove the rehearsal slice. It changes no runtime or distribution state.
