"""Replace only exact Azure official Ubuntu archive tokens, never trust settings."""
from collections import Counter
from pathlib import Path
import sys
import os
import re
import stat
import tempfile

AZURE = re.compile(rb"(?<!\S)(https?://)azure\.archive\.ubuntu\.com(/ubuntu/?)(?=[ \t\r\n]|$)")
ARCHIVE = re.compile(rb"https?://archive\.ubuntu\.com/ubuntu/?")
SECURITY = re.compile(rb"https?://security\.ubuntu\.com/ubuntu/?")
SUITES = frozenset({b"noble", b"noble-updates", b"noble-security", b"noble-backports"})
OVERRIDES = frozenset({b"trusted", b"allow-insecure", b"allow-weak", b"allow-downgrade-to-insecure",
                       b"check-valid-until", b"check-date"})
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


def source_entries(before, *, deb822):
    """Read bounded active source declarations, never report raw URIs."""
    if deb822:
        for block in re.split(rb"\r?\n[ \t]*\r?\n", before):
            fields = {}
            current = None
            malformed = False
            for line in block.splitlines():
                line = line.split(b"#",1)[0]
                if not line.strip():
                    continue
                if line.startswith((b" ",b"\t")):
                    if current is None:
                        malformed = True
                    else:
                        fields[current] += b" " + line.strip()
                    continue
                name,sep,value = line.partition(b":")
                current = name.lower()
                if not sep or current in fields:
                    malformed = True
                fields[current] = value.strip()
            if fields.get(b"enabled",b"yes").lower() == b"no":
                continue
            if not fields.get(b"uris"):
                continue
            trusted = (not malformed and fields.get(b"signed-by") == OFFICIAL_KEYRING
                       and not OVERRIDES.intersection(fields) and b"deb" in fields.get(b"types",b"").split())
            yield fields[b"uris"].split(), fields.get(b"suites",b"").split(), trusted
    else:
        for line in before.splitlines():
            active=line.split(b"#",1)[0].strip()
            parsed=re.fullmatch(rb"(deb|deb-src)[ \t]+(?:\[([^]]*)\][ \t]+)?([^ \t]+)[ \t]+([^ \t]+)(?:[ \t]+.*)?",active)
            if parsed:
                kind, options, uri, suite=parsed.groups()
                opts=(options or b"").split()
                trusted=(kind==b"deb" and opts.count(b"signed-by="+OFFICIAL_KEYRING)==1
                         and sum(option.lower().startswith(b"signed-by=") for option in opts)==1
                         and not any(option.lower().split(b"=",1)[0] in OVERRIDES for option in opts))
                yield [uri], [suite], trusted


def classify(uri):
    if AZURE.fullmatch(uri):
        return "azure"
    if ARCHIVE.fullmatch(uri):
        return "archive"
    if SECURITY.fullmatch(uri):
        return "security"
    return "other"


def inventory(paths):
    counts=Counter()
    contents=[]
    if len(paths)>64:
        raise ValueError("Too many source files; controlled acquisition refused.")
    for path in paths:
        try:
            info=path.lstat()
        except FileNotFoundError:
            counts["missing"]+=1
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
                or info.st_mode & 0o022 or info.st_size>65536):
            counts["unsafe_files"]+=1
            continue
        counts["safe_files"]+=1
        before=path.read_bytes()
        contents.append((path,info,before))
        for uris,suites,trusted in source_entries(before,deb822=path.suffix==".sources"):
            for uri in uris:
                category=classify(uri)
                counts[category]+=1
                for suite in suites:
                    name=suite.decode("ascii") if suite in SUITES else "other"
                    counts["suite_"+name]+=1
                if trusted and suites and all(suite in SUITES for suite in suites):
                    counts[category+"_signed_noble"]+=1
    return counts,contents


def plan_inventory(paths, *, rewrite_paths=SOURCES):
    counts,contents=inventory(paths)
    # Only fixed categorical keys/numbers; never expose other-host URLs,
    # custom signing material, nonstandard suite labels, or file contents.
    keys=("safe_files","unsafe_files","missing","azure","archive","security","other",
          "azure_signed_noble","archive_signed_noble","security_signed_noble","other_signed_noble",
          "suite_noble","suite_noble-updates","suite_noble-security","suite_noble-backports","suite_other")
    print("APT source categories: "+", ".join(f"{key}={counts[key]}" for key in keys),file=sys.stderr)
    if counts["unsafe_files"]:
        raise ValueError("Unsafe Ubuntu source configuration; controlled acquisition refused.")
    # Do not override or broaden any recognized official source's trust.
    for category in ("azure","archive","security"):
        if counts[category] != counts[category+"_signed_noble"]:
            raise ValueError("Recognized Ubuntu source has incompatible signing or suite policy.")
    changes=[]
    for path,info,before in contents:
        if path not in rewrite_paths:
            continue
        after=rewrite_content(before,deb822=path.suffix==".sources")
        if before!=after:
            changes.append((path,info,after))
    if changes:
        # All active Azure declarations must be inside the exact rewrite
        # boundary. Refuse partial rewrites or unsupported multiline syntax.
        covered=sum(sum(classify(uri)=="azure" for uri in uris)
                    for path,_,before in contents if any(path==change[0] for change in changes)
                    for uris,_,_ in source_entries(before,deb822=path.suffix==".sources"))
        remaining=sum(sum(classify(uri)=="azure" for uri in uris)
                      for path,_,after in changes
                      for uris,_,_ in source_entries(after,deb822=path.suffix==".sources"))
        if covered!=counts["azure"] or remaining or not counts["azure"]:
            raise ValueError("Azure declaration outside the exact rewrite boundary.")
        return "rewritten",changes
    if counts["azure"]:
        raise ValueError("Azure declaration outside the exact rewrite boundary.")
    if counts["archive_signed_noble"]:
        return "configured",[]
    raise ValueError("No exact signed Azure or already-configured official archive source found.")


def planned_changes(paths=SOURCES):
    """Historical strict rewrite-only helper; no fallback if no change."""
    mode,changes=plan_inventory(paths)
    if mode!="rewritten":
        raise ValueError("No exact signed Azure Ubuntu archive URI found; no fallback used.")
    return changes


def main():
    if os.geteuid()!=0:
        raise SystemExit("Only the disposable hosted runner root may inspect or rewrite its source list.")
    # Include active files in the standard apt directory for category-only
    # diagnosis. Rewrite eligibility is still limited to the two exact files.
    directory=Path("/etc/apt/sources.list.d")
    paths=tuple(dict.fromkeys((*SOURCES,*sorted(p for p in directory.iterdir()
                                            if p.suffix in {".sources",".list"}))))
    try:
        mode,changes=plan_inventory(paths)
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
    print(mode)


if __name__ == "__main__":
    main()
