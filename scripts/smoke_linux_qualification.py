"""Replay the actual private installed workspace twice in one disposable profile.

Run under the same network-isolated Xvfb and D-Bus envelope as the other
installed tests. This driver does not claim provider-attempt tracing, physical
keyboard/suspend coverage, or cold disk conditions.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def run(binary: str):
    outer_runtime = os.environ.get("XDG_RUNTIME_DIR")
    with tempfile.TemporaryDirectory(prefix="pb-workspace-qualification-") as directory:
        root = Path(directory)
        dirs = {key: root / leaf for key, leaf in {
            "HOME":"home", "XDG_CACHE_HOME":"cache", "XDG_CONFIG_HOME":"config", "XDG_DATA_HOME":"data",
        }.items()}
        for path in dirs.values():
            path.mkdir(mode=0o700)
        environment = os.environ | {key:str(path) for key, path in dirs.items()}
        if outer_runtime:
            environment["XDG_RUNTIME_DIR"] = outer_runtime
        (dirs["XDG_DATA_HOME"] / ".productbrain-draft-smoke").write_text("fixture!\n", encoding="utf-8")
        for argument, phase in (("workspace-qualification", "first"), ("workspace-qualification-reopen", "reopen")):
            started = time.monotonic()
            command = [binary, f"--draft-smoke-{argument}"]
            process = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=25)
            elapsed = round((time.monotonic() - started) * 1000)
            rows = [json.loads(line.removeprefix("PRODUCTBRAIN_DRAFT ")) for line in process.stdout.splitlines()
                    if line.startswith("PRODUCTBRAIN_DRAFT ")]
            assert process.returncode == 0 and len(rows) == 1, (phase, process.returncode, process.stdout, process.stderr)
            assert rows[0]["phase"] == phase and rows[0]["verified"] is True, rows[0]
            timings = rows[0]["result"]["times"]
            assert timings["nativeReadyMs"] >= 0 and 0 <= timings["rendererReadyMs"] <= timings["draftReadyMs"], timings
            print(json.dumps(rows[0] | {"scenarioProcessMs":elapsed}, sort_keys=True), flush=True)


if __name__ == "__main__":
    run(sys.argv[1])
