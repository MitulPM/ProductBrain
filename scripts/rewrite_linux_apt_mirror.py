"""Replace only exact Azure official Ubuntu archive tokens, never trust settings."""
from pathlib import Path
import os
import re
import stat
import tempfile

AZURE = re.compile(rb"(?<!\S)(https?://)azure\.archive\.ubuntu\.com(/ubuntu/?)(?=[ \t\r\n]|$)")
OFFICIAL_KEYRING = b"/usr/share/keyrings/ubuntu-archive-keyring.gpg"
SOURCES = (Path("/etc/apt/sources.list.d/ubuntu.sources"), Path("/etc/apt/sources.list"))


def rewrite_content(before: bytes, *, deb822: bool) -> bytes:
    result = []
    # Preserve all original separators and comments.
    for block in re.split(rb"(\r?\n[ \t]*\r?\n)", before):
        lines = []
        for line in block.splitlines(keepends=True):
            active, comment, rest = line.partition(b"#")
            if active.lstrip().startswith((b"URIs:", b"deb ", b"deb-src ", b"deb\t", b"deb-src\t")):
                changed = AZURE.sub(rb"\1archive.ubuntu.com\2", active)
                if changed != active:
                    # No override/suppression of signature or expiry checking.
                    if deb822:
                        if not re.search(rb"(?mi)^Signed-By:[ \t]*" + re.escape(OFFICIAL_KEYRING) + rb"[ \t]*\r?$", block):
                            raise ValueError("Unsupported Ubuntu signing keyring; no fallback used.")
                        if re.search(rb"(?mi)^(?:Trusted|Allow-Insecure|Allow-Weak|Allow-Downgrade-To-Insecure|Check-Valid-Until|Check-Date):", block):
                            raise ValueError("Ubuntu source overrides signature or freshness policy; no fallback used.")
                    else:
                        if not re.search(rb"(?i)\[([^\]]*[ \t])?signed-by=" + re.escape(OFFICIAL_KEYRING) + rb"(?:[ \t]|\])", active):
                            raise ValueError("Unsupported Ubuntu signing keyring; no fallback used.")
                        if re.search(rb"(?i)\b(?:trusted|allow-insecure|allow-weak|allow-downgrade-to-insecure|check-valid-until|check-date)\s*=", active):
                            raise ValueError("Ubuntu source overrides signature or freshness policy; no fallback used.")
                active = changed
            lines.append(active + comment + rest)
        result.append(b"".join(lines))
    return b"".join(result)


def planned_changes(paths=SOURCES):
    changes = []
    for path in paths:
        # lstat catches broken symlinks as well.
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or info.st_mode & 0o022 or info.st_size > 65536):
            raise ValueError("Unsafe Ubuntu source configuration; no fallback used.")
        before = path.read_bytes()
        after = rewrite_content(before, deb822=path.suffix == ".sources")
        if before != after:
            changes.append((path, info, after))
    if not changes:
        raise ValueError("No exact signed Azure Ubuntu archive URI found; no fallback used.")
    return changes


def main():
    if os.geteuid() != 0:
        raise SystemExit("Only the disposable hosted runner root may rewrite its source list.")
    try:
        changes = planned_changes()
    except ValueError as error:
        raise SystemExit(str(error)) from error
    for path, info, after in changes:
        fd, tmp = tempfile.mkstemp(prefix=".pb-ubuntu.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                os.fchown(handle.fileno(), info.st_uid, info.st_gid)
                os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
                handle.write(after)
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
