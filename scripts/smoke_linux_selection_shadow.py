"""Observation only: classify exact native-proof inputs; never selects/skips a gate."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MARKER = re.compile(r"PRODUCTBRAIN_[A-Z0-9_]+_PASS\b")
SHA = re.compile(r"[0-9a-f]{40}")


def registry_count(root):
    registered = json.loads((root / "scripts/smoke_linux_marker_registry.json").read_text())
    actual = set(MARKER.findall((root / "scripts/verify_desktop_linux.sh").read_text()))
    markers = registered["literal_markers"]
    if (registered["schema"] != 1 or registered["gate"] != "full"
            or len(markers) != len(set(markers)) or set(markers) != actual):
        raise ValueError("native literal marker registry differs from wrapper")
    return len(markers)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], timeout=10)


def evaluate(root, base, head):
    """Unknown, renamed, deleted and mixed inputs never narrow the selection."""
    count = registry_count(root)
    result = {"kind":"native-selection-shadow", "authoritative":"existing-full-gate",
              "literal_marker_count":count, "recommendation":"full", "reason":"unavailable"}
    if not (SHA.fullmatch(base) and SHA.fullmatch(head)):
        return result
    try:
        if git(root, "rev-parse", "HEAD").strip().decode("ascii") != head:
            return result
        if git(root, "rev-parse", "HEAD^1").strip().decode("ascii") != base:
            return result
        raw = git(root, "diff", "--name-status", "--no-renames", "-z", base, head, "--")
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return result
    fields = raw.rstrip(b"\0").split(b"\0") if raw else []
    if len(fields) % 2:
        return result
    status_paths = list(zip(fields[0::2], fields[1::2]))
    result["changed_file_count"] = len(status_paths)
    # Deliberately narrow: additions, deletions, renames, unknown paths,
    # build/test/CI changes and mixed changes are full. No names logged.
    if status_paths and all(status == b"M" and (path == b"README.md" or
            re.fullmatch(rb"docs/[A-Za-z0-9_-]+\.md", path)) for status, path in status_paths):
        result.update(recommendation="docs-only-review-hint", reason="reviewed-paths-only")
    else:
        result["reason"] = "shared-or-unknown-inputs"
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    args = parser.parse_args()
    try:
        result = evaluate(ROOT, args.base, args.head)
    except (OSError, ValueError, KeyError, TypeError):
        # A stale registry cannot turn the full gate off or claim narrower coverage.
        result = {"kind":"native-selection-shadow", "authoritative":"existing-full-gate",
                  "recommendation":"full", "reason":"registry-unavailable"}
    print("Native CI shadow: "+json.dumps(result,sort_keys=True,separators=(",",":")))


if __name__ == "__main__":
    main()
