# Development

The first generation is frozen in Git history and published release tags. Production development starts from the new repository foundation, with no inherited application tree or dependency graph.

## Branches

- `main`: reviewed public state. Production cutover is a pull request, not a direct push.
- `develop/productbrain-production`: production integration after the foundation is ready.
- `feat/<slice>`, `fix/<behavior>`, `docs/<topic>`: short-lived branches that target production integration.
- `release/<version>`: create only when an approved release candidate needs it. Existing Git tags identify earlier releases.

Historical branches are not active development targets. Refer to immutable commits or published tags when discussing old behavior. Do not infer compatibility of a new runtime from the previous release.

## Checks and dependencies

Run `python -m unittest discover -s tests -v` and `python scripts/check_repository.py`. No package installation is needed for the repository foundation. Add runtime manifests and lockfiles only with an implemented slice. Commit matching lockfiles, document versions and licenses, and run offline or fixture-based verification where applicable. Never commit build output, private plans or local data.
