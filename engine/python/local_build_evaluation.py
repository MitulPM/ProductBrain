"""Read one selected build/run against approved checks and admitted evidence.

No paths, observations or numerical expectations come from a renderer.
Resolvers below are supplied by the authenticated local owner and runner.
This read cannot create an approval, alter product knowledge, or admit proof.
"""
if __package__:
    from .approved_build_target import bind,ReviewedChecks,ObservedBuild
    from .implementation_evidence import ObservationSnapshot
    from .outcome_evaluation import Coverage,evaluate
else:
    from approved_build_target import bind,ReviewedChecks,ObservedBuild
    from implementation_evidence import ObservationSnapshot
    from outcome_evaluation import Coverage,evaluate


def verify_selected_build(selection, *, live, admitted, now):
    """Trusted live() returns current approved state, reviewed checks and run.

    admitted(target) must use the authorized ledger read_snapshot operation.
    Re-resolve authority and the run after I/O; never substitute a previous run.
    """
    unavailable={"state":"unverified","reason":"no_current_approved_build_proof"}
    try:
        resolved=live(selection)
        if not isinstance(resolved,tuple) or len(resolved)!=3:
            return unavailable
        approved,checks,build=resolved
        if not isinstance(checks,ReviewedChecks) or not isinstance(build,ObservedBuild):
            return unavailable
        target,assertions=bind(approved,checks,build)
        snapshot=admitted(target)
        if not isinstance(snapshot,ObservationSnapshot) or snapshot.target!=target or live(selection)!=resolved:
            return unavailable
        value=evaluate(target,assertions,snapshot.records,Coverage.from_snapshot(snapshot),
            now=now(),built_at=build.built_at,authorized=snapshot.records.__contains__)
    except (ValueError,TypeError,KeyError,OSError):
        return unavailable
    return {"state":"build_evaluation","approval_receipt":checks.baseline_receipt,"check_receipt":checks.check_receipt,
            "run":build.run,"environment":build.environment,"artifact_digest":build.artifact_digest,
            "checks":value["checks"],"coverage_complete":value["coverage_complete"],"all_pass":value["all_pass"]}
