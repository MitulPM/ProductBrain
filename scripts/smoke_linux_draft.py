"""Check actual offline installed draft persistence and restored keyboard focus."""
import json
import os
from pathlib import Path
import subprocess
import sys

MARKER = "PRODUCTBRAIN_DRAFT "


def invoke(binary, phase):
    run = subprocess.run(
        [binary, f"--draft-smoke-{phase}"], capture_output=True, text=True, timeout=25,
    )
    records = [json.loads(line.removeprefix(MARKER)) for line in run.stdout.splitlines()
               if line.startswith(MARKER)]
    assert run.returncode == 0 and len(records) == 1, (phase, run.returncode, run.stdout, run.stderr)
    return records[0]


def main(binary):
    root = Path(os.environ["XDG_DATA_HOME"])
    marker = root / ".productbrain-draft-smoke"
    with marker.open("x", encoding="utf-8") as handle:
        handle.write("fixture!\n")
    try:
        seed = invoke(binary, "seed")
        assert seed["state"] == "saved" and seed["revision"] == 1 and seed["receipt"], seed
        stale = invoke(binary, "conflict")
        assert stale == {"state": "conflict", "revision": 1}, stale
        reopened = invoke(binary, "reopen")
        assert reopened == {
            "state": "focus", "case_id": "a" * 32, "case_name": "Paid editor control",
            "outcome": "Keep editing rights", "revision": 1, "focused": True,
        }, reopened
        print("Installed draft smoke: durable receipt, stale save refused, saved case content and keyboard focus restored after restart.")
    finally:
        marker.unlink()


if __name__ == "__main__":
    main(sys.argv[1])
