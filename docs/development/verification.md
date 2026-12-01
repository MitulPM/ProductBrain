# Verification and enforcement

Use [development setup](../DEVELOPMENT.md) to run the app. Check the behavior that changed, including the relevant failure path, then run the applicable broader checks before delivery. Keep fixtures synthetic and databases disposable.

| Rule | Enforcement |
|---|---|
| Syntax, imports, stable behavior, build and package install | CI runs Ruff correctness checks, Python and frontend tests, TypeScript typecheck and lint, the built frontend and wheel/sdist installation. |
| Formatting and diff hygiene | Run `git diff --check` locally, follow Python conventions and use Ruff format on new modules. CI format-checks the new documentation checker. Existing Python is kept out of formatting-only rewrites. |
| Private content and committed secrets | CI scans all Git refs it checks out with Gitleaks and redacts findings. Before publication scan the exact history and check filenames, fixtures and images manually. A scanner is a backstop for review. |
| Dependencies | CI installs from the frontend lockfile, rejects high or critical runtime advisories with npm audit, and checks installed package consistency with pip. Core Python has no runtime dependencies. Review optional semantic dependencies separately in their provisioned environment. |
| Documentation | CI runs `python scripts/check_doc_links.py` for tracked Markdown local link targets. Verify changed fragment links and external URLs during review. |
| Product scope, architecture and compatibility | Specification and PR review check the problem, non-goals, affected modules, compatibility, exceptions and acceptance evidence. |
| External data or paid calls, destructive Git or data changes, publication | Obtain explicit owner authorization. Do not automate consent. |

Never delete or weaken a meaningful test to turn a check green. Assert outcomes such as an exact span, retained state, an atomic rollback or a grounded error. Identify the test type in evidence: unit, integration, browser or external. Record the commands, fixtures, results and meaningful skips. Mocked provider tests establish transport and fallback behavior. Live answer quality requires an authorized provider run. Browser automation establishes neither screen-reader nor physical-device use.

Run `uvx --from ruff==0.17.6 ruff check productbrain scripts tests` for Python lint and `gitleaks git --redact --no-banner --log-opts='--all' .` for history scanning. Two Browser Harness input scripts receive their helper names from the harness at runtime, so only those files have the undefined-name exception. Dependency advisory checks query the npm registry.

Default CI stays offline for model behavior. Use the [optional MiniLM environment](../INSTALL.md#optional-minilm) for semantic smoke tests and the existing browser harness for affected user journeys. Diagnose failures from actual job logs and rerun affected checks before reporting completion. Do not repeatedly run unrelated expensive suites on documentation changes.
