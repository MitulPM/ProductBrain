"""Optional only: exact startup must actually complete before inherited FD.
Runs in one existing verified offline nonroot namespace; no model/turn/grant.
No shell flag can substitute for the result of the actual startup probe.
"""
import json
import os
from pathlib import Path
import signal
import tempfile

if __package__:
    from . import smoke_codex_startup_characterization as startup
    from . import smoke_codex_fd_inheritance as inherited
else:
    import smoke_codex_startup_characterization as startup
    import smoke_codex_fd_inheritance as inherited


def observed(result):
    # A complete exact fixed startup result, not a boolean supplied by env.
    if type(result) is not dict or set(result)!={"state","call_categories","first_path_classes"} or result["state"]!="startup-observed":
        return False
    calls=result["call_categories"];paths=result["first_path_classes"]
    expected_calls=set(startup.CALLS)|{"other","unparsed","resumed","signals_or_exits"}
    expected_paths={"pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"}
    return (type(calls) is dict and set(calls)==expected_calls and type(paths) is dict and set(paths)==expected_paths
            and all(type(n) is int and 0<=n<=startup.TRACE_LINES for n in (*calls.values(),*paths.values()))
            and sum(calls.values())<=startup.TRACE_LINES and calls["file"]>0 and calls["process"]>0
            and sum(paths.values())==calls["file"])


def main():
    if os.environ.get("PB_CODEX_FD_CHARACTERIZATION")!="1":
        raise SystemExit("Combined Codex capability held: explicit opt-in required.")
    runner,binary=startup.qualified_binary()
    with tempfile.TemporaryDirectory(prefix="pb-startup-",dir=runner) as folder:
        result=startup.probe(binary,Path(folder))
    print(json.dumps({"kind":"codex-startup-characterization","qualifies_recipient":False,
                      "qualifies_product":False,"confined":False,"complete_trace":False,**result},sort_keys=True),flush=True)
    if not observed(result):
        result={"state":"fd-inheritance-held","phase":"startup_not_observed"}
    else:
        # Recheck the same exact pinned binary/hash and offline namespace.
        checked_runner,checked_binary=startup.qualified_binary()
        if (checked_runner,checked_binary)!=(runner,binary):
            result={"state":"fd-inheritance-held","phase":"binary_changed"}
        else:
            try:
                with tempfile.TemporaryDirectory(prefix="pb-fd-control-",dir=runner) as folder:
                    result=inherited.run(binary,Path(folder))
            except inherited.CleanupHeld as error:
                result=error.safe_result
            except OSError:
                result=inherited.CleanupHeld("temp_cleanup").safe_result
    print(json.dumps({"kind":"codex-inherited-channel-characterization","qualifies_product":False,
                      "qualifies_recipient":False,"confined":False,**result},sort_keys=True),flush=True)


if __name__=="__main__":
    # Outer bounded timeout first sends TERM; unwind owned subprocess cleanup.
    def interrupted(_signum,_frame):
        raise SystemExit("Combined Codex capability interrupted.")
    signal.signal(signal.SIGTERM,interrupted)
    try:
        main()
    except (OSError,ValueError,KeyError,RuntimeError):
        raise SystemExit("Combined Codex capability held.") from None
