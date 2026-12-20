"""Offline presence inventory, not qualification. Never launches a host or reads config."""
import argparse
from datetime import datetime, timezone
import json
import platform
import shutil

CANDIDATES = (
    ("codex-cli", ("codex",), "project skill and local stdio"),
    ("claude-code", ("claude",), "project skill and local stdio"),
    ("cursor", ("cursor", "cursor-agent"), "clean project with local stdio"),
    ("copilot", ("copilot", "code", "code-insiders"), "Copilot CLI or clean VS Code extension profile"),
    ("gemini-cli", ("gemini",), "clean project with local stdio"),
    ("generic-mcp", (), "independent local stdio client"),
)


def inventory(find=shutil.which):
    rows = []
    for host, candidates, entrance in CANDIDATES:
        found = next((candidate for candidate in candidates if find(candidate)), None)
        availability = ("candidate-executable" if found else "not-on-path") if candidates else "no-specific-executable"
        rows.append({
            "host":host, "availability":availability, "candidate":found, "version":None,
            "probe_entrance":entrance, "skill_discovery":"unverified", "scoped_read":"unverified",
            "native_launch":"unsupported", "native_return":"unsupported", "removal":"unverified",
            "fallback":"owner-reviewed-file", "offer_host_launch":False,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps({
        "observed_at":datetime.now(timezone.utc).date().isoformat(),
        "os":platform.system(), "arch":platform.machine(),
        "provenance":"path-inventory-only", "hosts":inventory(),
    }, indent=2))


if __name__ == "__main__":
    main()
