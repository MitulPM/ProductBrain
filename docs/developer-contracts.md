# Developer and QA contracts (PRB-058)

The v1 context packet and PRB-056 portable v2 handoff preserve local selected text and references. Neither establishes an executable expected outcome, defines a forbidden side effect, or supplies an engineering/QA serializer. The isolated PRB-058 helper deliberately consumes typed, already authorized assertions instead of inferring them from prose. It introduces no schema migration, app navigation, provider, or dispatch capability.

## Integration contract

`developer_contracts.build(handoff, checks, allowed_sources, format_id=…, now=…, disabled=…)` accepts a verified local PRB-056 envelope, a bounded tuple of `Check` lines, and explicit exact `(case ID, citation)` grants. The trusted owner boundary supplies its effective scope and current UTC. Each line matches an exact selected record and wording. A source must be selected on that record and separately authorized. An open question or rejected alternative cannot assert a positive expected outcome. Each selected case, qualifier, question, required line and protected control is covered by a typed ready or blocked check. A protected control cannot omit its exact cited references or negative safeguards. No arbitrary `Check` mutates the original decision or automatically becomes an approved exception.

| Output | Required handoff audience | Format behavior |
| --- | --- | --- |
| `engineering-markdown` | `engineering` | One inert JSON code block after fixed copy. Control text cannot break the fence or create active Markdown. |
| `coding-agent-json` | `coding-agent` | Canonical UTF-8 JSON with fixed fields, both exact handoff digests, scope, and semantic check digest. No executable tool manifest. |
| `qa-csv` | `qa` | Fully quoted CSV. Unicode NFKC is used only to detect a formula prefix after whitespace, BOM, or control characters; a flagged cell receives a leading apostrophe, with explicit reversible `neutralizedColumns`. Authored content is not normalized. |
| `gherkin` | None | Disabled until a real parser and typed Given/When/Then adapter are qualified; it does not fall back to forged plain Gherkin. |

Every artifact carries exact decision revision, selection-bound handoff digest, intended audience, expiry and disabled transfer/execution. These local digests bind bytes/meaning; they do not grant rights. A fresh handoff is required to change audience or build after expiry. Investor does not reuse a QA contract: only separately approved external-facing local wording can be rendered by the upstream audience adapter, keeping literal safeguards and excluding internal IDs. No content is sent. Individual renderer switches do not alter the typed assertions, so disabling one leaves the other local formats available.

## Local evidence and limits

```sh
python -m unittest tests.test_developer_contracts tests.test_portable_handoff tests.test_context_packet
```

The tests use disposable SQLite evidence, actual Pandoc GFM parsing into code-block AST, Python JSON, and Python CSV read from files. The same exact scopes/seat safeguard/CRLF/quotes and typed semantic digest survive three outputs; forbidden spreadsheet-like prefixes and hostile Markdown remain inert. If Pandoc is not installed, the real GFM integration test is reported skipped, not passing. CSV compatibility in an actual spreadsheet app and installed Artifact Studio integration still require independent evidence. This implementation does not assess natural-language agreement between two different typed checks, prove the outcomes verified, or enable production agents. Rollback removes the independent helper/tests only.
