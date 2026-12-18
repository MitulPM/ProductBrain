"""Synthetic local reader only; no process launch, provider, or registration."""
if __package__:
    from .background_policy import BackgroundPolicy, INTERVAL_MS
else:
    from background_policy import BackgroundPolicy, INTERVAL_MS


def exercise():
    policy = BackgroundPolicy()
    reads = []
    generation = "one"

    def grant(scope):
        return generation if scope == "Local fixture" else None

    def read(scope):
        reads.append(scope)

    off = policy.status()
    assert off["scope"] is None and policy.prepare(INTERVAL_MS, grant) is None
    policy.opt_in("Local fixture", 0)
    assert policy.status()["last"] is None and policy.status()["next"] == INTERVAL_MS
    policy.transition("hide")
    assert policy.status()["window"] == "hidden"
    policy.transition("close")
    assert policy.status()["window"] == "closed"
    old = policy.prepare(INTERVAL_MS, grant)
    assert old is not None
    policy.transition("sleep")
    policy.disable()
    policy.transition("wake")
    assert policy.prepare(2 * INTERVAL_MS, grant) is None
    assert not policy.dispatch(old, 2 * INTERVAL_MS, grant, read) and not reads
    policy.opt_in("Local fixture", 0)
    pending = policy.prepare(INTERVAL_MS, grant)
    generation = None
    assert not policy.dispatch(pending, INTERVAL_MS, grant, read) and not reads
    policy.transition("offline")
    generation = "two"
    assert policy.prepare(3 * INTERVAL_MS, grant) is None
    policy.transition("online")
    retry = policy.prepare(3 * INTERVAL_MS, grant)
    assert policy.dispatch(retry, 3 * INTERVAL_MS, grant, read)
    assert reads == ["Local fixture"] and policy.status()["last"] == 3 * INTERVAL_MS
    assert policy.prepare(3 * INTERVAL_MS, grant) is None
    policy.transition("quit")
    assert policy.prepare(5 * INTERVAL_MS, grant) is None
    return {"state":"background_fixture", "default_off":True, "revoked_blocked":True,
            "wake_rechecked":True, "local_reads":len(reads)}
