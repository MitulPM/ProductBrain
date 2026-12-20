# Agent host compatibility

Observation: **2026-12-20 UTC, Linux x86_64**, evaluated from `bd5ddbd33ff20b174f61be2a8a75b507429d901c` (tree `208bc5dd532a45c05e14074b6d00c15008732c45`). The qualification script does not access host settings, credentials, or models. This pass did not change any normal host profile or register a new agent.

| Host and version observed | Test entrance | Skill discovery | Exact read / denial | Launch / return | Removal |
|---|---|---|---|---|---|
| Codex CLI **0.172.0-alpha.2** | Real app-server, temporary HOME and project | `skills/list` absent → enabled → absent, legacy skill retained | Not rerun here; existing installed Linux scenario calls `productbrain_context_read` for two separate leases and probes denied/scope/expiry | Not run; no model turn | Real discovery proved ProductBrain skill removal; no shared settings touched |
| Claude Code, no binary found | Existing Claude-shaped disposable config fixture, not a Claude process | Unverified | Synthetic-shaped adapter only; see [Claude qualification](claude-code-qualification.md) | Unsupported | Synthetic cleanup only |
| Cursor, no binary found | Proposed clean local project profile | Unverified | Unverified | Unsupported | Unverified |
| VS Code with Copilot or Copilot CLI, no binary found | Proposed clean VS Code extension or CLI profile; separate trials | Unverified | Unverified | Unsupported | Unverified |
| Gemini CLI, no binary found | Proposed clean local project profile | Unverified | Unverified | Unsupported | Unverified |
| Generic MCP; **2025-06-18 protocol**, no named host binary implied | Independent fixture client against ProductBrain stdio | Not applicable to protocol; handshake and `tools/list` are not skill discovery | Source fixture: exact CRLF quote, simulated expired/reopened owner scope, cross-reference and forged approval denial | No launch or return | Fixture shut down cleanly; no configuration installed |

“No binary found” means not on the active executable search path, not that the client is unavailable generally. Do not upgrade these rows on the strength of an executable, successful handshake, another host's test, or a screen mock. The existing UI has no host launch buttons for these additional targets. Keep those actions absent; the existing fallback is an owner-inspected, reviewed portable file. Do not silently upgrade a fallback to a local bridge or a background handoff.

## Exact replays

- `python scripts/probe_additional_hosts.py` reports presence only. VS Code's executable alone is not evidence that the Copilot extension is installed.
- `python scripts/probe_codex_skill_discovery.py` ran against the real local Codex binary without a model turn. It tested three separate app-server launches in disposable directories. The pinned installed read route is independently covered by `scripts/smoke_linux_codex.py`, reached through `scripts/smoke_linux_draft.py`; don't infer the read result from the skills-list replay.
- `python -m unittest discover -s tests -p 'test_additional_host_qualification.py'` exercises the actual bounded stdio dispatch against an in-memory owner fixture for expiry/reload. No external host is claimed. The stdio protocol itself also has installed smoke coverage in `scripts/smoke_linux_mcp.py`.
- Additional host promotion requires the named real version and OS, clean profile, exact installed read, expired and forged-action refusal, safe resume, and native removal evidence preserving unrelated configuration. Record applicable skills and host-only routes separately. If only a portable exchange is verified, label it as such.

No runtime dependency, route, permission or storage change. Revert the docs, inventory script and source tests together to remove this qualification slice. Exact evidence from these runs is not release qualification.
