# Disposable process-recovery qualification

The prior local-job and draft lock contracts remain unchanged. The two new
stdlib tests run the real SQLite-backed investigation queue in temp storage,
then terminate a child inside the completion transaction or immediately
after commit before any response. A reopened process validates SQLite
integrity, expiry, exact read-only receipt lookup, no repeated completion,
and no policy effect. The seeded prior build remains referenced.

Replay with:
`python -m unittest discover -s tests -p test_investigation_process_recovery.py`

This proves local job persistence. It is not a qualification of real outbound
delivery, backup/import power loss, injected process death during grouped
approval, physical suspend, clock drift, or installed multi-client recovery
across a workspace restore. Incomplete paths stay in manual recovery; no
additional resumption, release, or user-workspace behavior is enabled.

## Fault matrix (local traces, not installed proof)

| Fault | Observed bounded proof | Still pending / do not auto-resume |
|---|---|---|
| Backup and import | Workspace reopen verifies exact draft and evidence bytes; the continuity fixture called `restore` rereads existing data, not backup/import. | Transfer-time interruption and workspace incarnation swap require verified staged backup/import and recovery. |
| Lease renewal | Local investigation exits before claim, after claim, before completion commit, and after commit; fake connector fixture uses SIGKILL on its page/checkpoint paths. | These are expiring claim/fence checks, not renewal-time termination. No automatic provider activity. |
| Grouped approval | Disposable SQLite subprocess exits before receipt INSERT after revision INSERT, or after entire commit before response; database integrity and foreign keys pass with zero or one exact approval and receipt. | Ordinary owner approval not enabled. No replay of ambiguous approval by guessing it failed. |
| Effect delivery | Local investigation result insertion is an atomic local effect. | No outbound provider delivery, retry, or idempotency proof. Leave uncertain effects in manual recovery. |
| Receipt lookup | Two matches to the same exact receipt after restart; absence reports unavailable, not an affirmative no-write terminal. | No death injected inside lookup itself; no resend based on absence/timeout. |
| Clock drift and laptop suspension | Injected forward clock demonstrates lease expiry and subsequent fence; connector fake clock exercises expiry/late return. | Backward wall-clock drift and real suspend/wake not qualified. |
| Two writers + restore | Isolated workspace-owner process lock test and separate grouped-approval race; separate scope/generation guards. | No combined restore under competing writers; reopen is not a backup restore. |

Grouped approval replay:
`python -B -m unittest discover -s tests -p test_grouped_approval_process_recovery.py`.
The test uses a normal subprocess timeout (10 s), a three-second SQLite
lock timeout, and the fixture database only. These are timeout bounds,
not measured installed startup latency. Forced child exit is not physical
power loss. No ordinary approval, policy mutation, provider call, or
background resumption is enabled by this suite.
