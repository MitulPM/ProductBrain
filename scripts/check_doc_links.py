"""Check repository-relative inline links and images in tracked Markdown."""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

INLINE_LINK = re.compile(r"\]\(\s*(?:<([^>]+)>|([^\s)]+))")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def check_links(root, tracked):
    missing = []
    for name in sorted(tracked):
        if Path(name).suffix.lower() != ".md":
            continue
        path = root / name
        fence = None
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            marker = FENCE.match(line)
            if marker and fence is None:
                fence = marker[1]
                continue
            if fence is not None:
                if (
                    marker
                    and marker[1].startswith(fence)
                    and not line[marker.end() :].strip()
                ):
                    fence = None
                continue
            for match in INLINE_LINK.finditer(line):
                link = urlsplit(match[1] or match[2])
                if link.scheme or link.netloc or not link.path:
                    continue
                target = (path.parent / unquote(link.path)).resolve()
                if not target.is_relative_to(root):
                    missing.append((name, number, link.path))
                    continue
                relative = target.relative_to(root).as_posix()
                if relative not in tracked and not any(
                    entry.startswith(relative + "/") for entry in tracked
                ):
                    missing.append((name, number, link.path))
    return missing


def main():
    root = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"], text=True
        ).strip()
    ).resolve()
    tracked = set(
        subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
        .decode()
        .rstrip("\0")
        .split("\0")
    )
    missing = check_links(root, tracked)
    for name, number, target in missing:
        print(f"{name}:{number}: missing tracked link target {target}", file=sys.stderr)
    if not missing:
        print("Tracked Markdown link targets verified.")
    return int(bool(missing))


if __name__ == "__main__":
    raise SystemExit(main())
