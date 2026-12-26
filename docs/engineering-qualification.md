# Engineering qualification

A ProductBrain qualification is evidence for one exact reviewed input, not a
release approval. Keep the current installed verifier authoritative while
improving instrumentation or execution. A passing test count, native marker,
software requirement and customer outcome are different things.

| Level | Entry | Required evidence | Exit or failure |
| --- | --- | --- | --- |
| Q0 — Candidate preflight | Exact tracked source, intended scope and base | Candidate commit/tree, approved changed paths, locked inputs, isolated fixtures and required scenario selection | Withhold on wrong source, scope, prerequisites or expected evidence |
| Q1 — Source and repository | Q0 complete | Repository unittest and governance checks, relevant TypeScript/Node tests and scoped regressions | No unexplained failures or required skipped checks |
| Q2 — Native package | Exact source qualified for packaging | Fresh locked Rust/npm/Python build, engine guard, package and engine digests | Reject missing/incompatible or changed package |
| Q3 — Installed preview | Exact reviewed candidate package and scenario contract | Required installed native markers, per-lane exits, packaged owner tests, explicit negative assertions, pinned rollback and raw authenticated CI logs | Missing, extra, stale, failed, cancelled or unverified evidence holds candidate |
| Q4 — Integrated qualification | Authorized expected-head merge into develop | Actual merged commit/tree, fresh package and complete Q1–Q3 evidence, exact requirement-specific review and transactional acceptance record | Do not promote a clause from local/preview results |
| Q5 — Distribution | Separately authorized exact release target/channel | Platform/signature/provenance, clean-machine install, compatibility, rollback and human release review | No release, tag, real migration or external transfer without approval |

## Measuring native qualification

The native driver emits human-readable monotonic phase timing. Set
`PB_NATIVE_PROFILE=1` only on an explicitly selected disposable hosted run
to add numeric, machine-readable observation profiles. Count tree-walk
invocations and visited nodes, wait attempts/predicate duration/sleep,
and fixed X11 operation categories. The timing spans are inclusive and
may overlap: do not sum them as CPU seconds. No labels, key contents,
source text, workspace locations or credentials belong in a profile.

Compare identical required scenarios, candidate inputs, runner class and
failure policy, with both cold/warm behavior reported. Keep all terminal
PASS evidence and the existing full verifier. A timing improvement is
not evidence until measured, and is not a reason to shorten a safety
settling interval, remove a negative assertion or replace native proof.

See [installed native qualification](installed-native-qualification.md)
and [development](development.md). A versioned scenario registry and
structured evidence aggregator remain separate, shadow-qualified work;
do not derive expected markers from the executed output or silently
switch the authoritative gate.
