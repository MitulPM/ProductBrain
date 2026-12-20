# Ordinary saved-draft evidence acceptance (private)

Pinned parent: `c3aac8caa97f11c6e5b7983ed4db815eea92a0bb`. The tests exercise the production evidence actions. The case is synthetic and uses only a new private temporary workspace; no fixture marker, provider, external agent, account or policy approval.

Ordinary operations: `read_draft`, `save_draft`, `add_evidence` for original and explicitly linked same-name correction, then `read_evidence` for exact original and corrected line 2, plus unavailable/malformed/out-of-range locators, then `read_draft` again. Assertions cover exact original UTF-8/CRLF bytes, new bytes and explicit predecessor, no substitution, and the same saved draft and receipt before/after. The new scenario combines evidence operations and unchanged saved draft; prior evidence action/storage tests exercise exact revisions alone, draft tests exercise write receipts alone, and prior Unix IPC tests exercise process identity/protocol but no product operation.

```sh
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p test_ordinary_evidence_owner.py -v
```

- **Local direct action/storage: passed**. Calls real evidence and draft action modules and reopens existing stores. It does not launch the desktop-owner process. The other 11 focused draft/evidence regressions passed.
- **Normal sidecar entry and Unix IPC: not verified locally**. The separate replay starts `python -m engine.python.handshake --workspace-owner` without a fixture marker, uses the exact private owner IPC operations/nonce/peer check on its own workspace, verifies the fixture command is denied, and restarts the owner before reading. Local AF_UNIX socket creation fails with EPERM, independently reproduced in the original IPC suite. Run the same command on disposable Linux with Unix sockets available; a skip is not a pass. No package, display or WebView is involved in this replay.
- **Read-only SQLite boundary:** the read cannot initialize a product identity, create schema, mutate evidence or repair a hot rollback journal. A WAL-mode database may still acquire SQLite `-wal` and `-shm` bookkeeping files. These are not product records. Do not bypass valid committed WAL state by treating the live database as immutable.
- **Ordinary installed GUI: not verified here**. Requires the exact installed Linux package and a clean graphical disposable Linux profile. Launch with no smoke args or marker, save one case, attach original/correction via the ordinary picker, reopen old exact lines and invalid reference, and confirm original bytes and saved case remain. Rank GUI focus/unsaved field continuity independently of the storage checks above. The existing marker-gated installed smoke is separate evidence.
