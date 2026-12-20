# Portable unconnected worker files (PRB-077)

Baseline `aa602ed`: existing PRB-056 private portable handoffs and PRB-058 developer/QA shapes bind exact owner-scoped controls, revisions, expiry and previews; they are not cloud-safe disclosure, and neither is the existing local job/reply transport.

This module makes a narrower **reviewed file**, not a connected host, authority grant or execution path. Caller supplies an already authorized PRB-056 coding-agent handoff and a separate trusted local redaction review matching its digest. Required selected lines, literal safeguards and exact qualifiers must survive in the minimal projection; if a protection would leak local handles or paths, preparation stops rather than rewriting it. Only intentionally reviewed descriptions are used; optional unselected source text is not carried along. Redaction also rejects literal private identifiers, obvious local path/URI patterns and credential key-value syntax. It is not a semantic secret scanner for arbitrary prose: upstream human review is still required.

The worker file is canonical UTF-8 JSON with the exact schema ID, opaque work ID, UTC issue and expiry, fixed owner-review provenance, disclosure exclusions, one reviewed question, and a bounded list of opaque numbered lines. It has no product/decision/receipt IDs, original evidence handles, paths, commands, runtime endpoint, provider names, hidden workspace data or credential fields. A separate private local receipt binds the opaque aliases to the exact chosen owner handoff, grant epoch, decision and selection, via the existing private digest and a digest of the inspected worker bytes. The private receipt never travels in the worker file. The module does not move files or start workers, hosted agents, accounts, tunnels, connections or jobs.

A return file uses the worker's stated return schema ID and exact opaque work and packet digest, and contains a bounded list of `{ref,text}` rows. Other fields (including approval, actions, tools, unknown cases) are refused. The current local handoff and UTC clock must be provided again by the trusted owner environment. An expired, revoked or changed decision/selection/grant makes a correlated reply historical, with no proposed contents disclosed by this parser. Matching work can only render untrusted text tagged for **pending local review**. Returning HTML-like button wording does not create a host control, receipt, policy update or recorded result. Digests never prove author identity, file origin or newly grant permissions.

When structured intake is disabled, it doesn't parse the return at all. The owner can still read the exact previously inspected local projection as selectable plain text, and the two original files remain unchanged. The module has no persistent storage. Remove it to roll back.

## Proof and limitation

```sh
python -m unittest tests.test_portable_cloud_work tests.test_portable_handoff tests.test_developer_contracts
```

The local deterministic fixture exchanges files through disposable storage, handing the worker function **only** the redacted worker file. It has no operational requirement for a local service or raw workspace database, and verifies private IDs, paths, quotes and refs are withheld. Exact round-trip, protected wording, missing selection, changed authority/decision/selection, expiry, digest tampering, forged approval and disabled recovery are covered. This is not an installed host test or proof of sandbox, physical-network isolation, an actual cloud job, released permissions, or external user behavior.

## Combined sealed fixture (PRB-077 and PRB-078)

The Linux pre-seed check adds the fixed native `--draft-smoke-portable-host` command. The existing private marker, zero-extra-argument guard and sealed process supervision restrict invocation to the fixed package replay. The internal sidecar sees its one dedicated environment guard, no stdin, no external configuration and no ordinary workspace owner. Its JSON contains only boolean outcomes; the temporary files are removed. The synthetic worker receives only the approved redacted file and writes a structured return file in the disposable directory. The local parser proves exact scope/expiry correlation, no implicit apply, and preservation of local plain text while intake is off.

The paired fixed host fixture checks inert/escaped markup, identical qualifiers/protections/citations in plain text and restricted view, exact selected inspect-only ProductBrain action in trusted chrome, generic expired/unsupported behavior and resource reauthorization. Its CSP declaration is offline/no-connect in the fixture; no actual cloud host, MCP Apps registration, native deep-link dispatch, external provider, remote service, transport, or real browser network restriction is exercised. This qualifies only benign recorded fixture behavior, and installed Linux package proof must come from its own CI result.
