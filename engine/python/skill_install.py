"""Project-local skill staging. Never edit host settings or provision a grant."""
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import sys

HOSTS = {"codex": ".agents/skills", "claude-code": ".claude/skills"}
ASSETS = ("SKILL.md", "references/read.md", "references/unavailable.md")
BUNDLE = Path(__file__).parent / "agent_skill/productbrain"
RECEIPT = ".productbrain-install.json"
VERSION = "1"
MAX = 65536


def pack(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def digest(data):
    return sha256(data).hexdigest()


def reject_links(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("linked paths are not supported")


def small_read(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("configuration changed")
    with path.open("rb") as stream:
        data = stream.read(MAX + 1)
    if len(data) > MAX:
        raise ValueError("configuration changed")
    return data


def plan(host, project):
    root = Path(project)
    if not root.is_absolute() or ".." in root.parts or not root.is_dir() or root == Path("/"):
        raise ValueError("choose an existing absolute project directory")
    if host not in HOSTS:
        raise ValueError("choose codex or claude-code")
    skills = root / HOSTS[host]
    target = skills / "productbrain"
    reject_links(target)
    if any(p.exists() and not p.is_dir() for p in (skills, skills.parent)):
        raise ValueError("skill configuration is not a directory")
    legacy = [
        f"{location}/productbrain-graph"
        for location in dict.fromkeys((HOSTS[host], ".codex/skills", "skills"))
        if (root / location / "productbrain-graph").exists()
        or (root / location / "productbrain-graph").is_symlink()
    ]
    assets = {name: small_read(BUNDLE / name) for name in ASSETS}
    base = {"version": VERSION, "host": host, "project": str(root),
            "legacy": legacy, "files": {name: digest(data) for name, data in assets.items()}}
    return root, target, assets, base


def receipt(base):
    return {"version": base["version"], "host": base["host"], "project": base["project"],
            "files": base["files"]}


def relative_changes(root, target, assets, base):
    result = {}
    for name, data in assets.items():
        path = str((target / name).relative_to(root))
        result[path] = "".join(unified_diff([], data.decode("utf-8").splitlines(True),
                                            fromfile="/dev/null", tofile=path))
    path = str((target / RECEIPT).relative_to(root))
    result[path] = "".join(unified_diff([], [pack(receipt(base)) + "\n"],
                                        fromfile="/dev/null", tofile=path))
    return result


def create_file(path, data, created):
    with path.open("xb") as stream:
        created.append(path)
        stream.write(data)


def install(action, host, project, approval=None):
    root, target, assets, base = plan(host, project)
    if action in {"preview", "install"}:
        if target.exists():
            raise ValueError("productbrain already exists; nothing was replaced")
        confirmation = digest(pack(base).encode())
        if action == "preview":
            return {"state": "preview", "confirmation": confirmation, "version": VERSION,
                    "legacy_unchanged": base["legacy"],
                    "diff": relative_changes(root, target, assets, base),
                    "host_settings_changed": False}
        if confirmation != approval:
            raise ValueError("preview again and pass the exact confirmation")
        target.parent.mkdir(parents=True, exist_ok=True)
        reject_links(target)
        target.mkdir()
        created = []
        made_refs = False
        try:
            (target / "references").mkdir()
            made_refs = True
            for name, data in assets.items():
                create_file(target / name, data, created)
            create_file(target / RECEIPT, (pack(receipt(base)) + "\n").encode(), created)
        except OSError:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            if made_refs:
                (target / "references").rmdir()
            target.rmdir()
            raise
        return {"state": "installed", "receipt": receipt(base), "legacy_unchanged": base["legacy"]}
    if action != "uninstall":
        raise ValueError("use preview, install, or uninstall")
    saved = small_read(target / RECEIPT)
    if saved != (pack(receipt(base)) + "\n").encode():
        raise ValueError("receipt changed or version differs; no files removed")
    refs = target / "references"
    reject_links(refs)
    if ({p.name for p in target.iterdir()} != {"SKILL.md", "references", RECEIPT}
            or {p.name for p in refs.iterdir()} != {"read.md", "unavailable.md"}
            or any(small_read(target / name) != data for name, data in assets.items())):
        raise ValueError("skill files changed; no files removed")
    # Only files under the versioned receipt; never prune host/project parents.
    for name in (*ASSETS, RECEIPT):
        (target / name).unlink()
    refs.rmdir()
    target.rmdir()
    return {"state": "uninstalled", "version": VERSION, "legacy_unchanged": base["legacy"]}


def main(args):
    try:
        if len(args) not in (3, 4) or (args[0] == "install") != (len(args) == 4):
            raise ValueError("use skill preview|install|uninstall HOST ABSOLUTE_PROJECT [CONFIRMATION]")
        print(pack(install(*args)))
        return 0
    except ValueError as error:
        print(pack({"state": "refused", "reason": str(error)}))
        return 2
    except OSError:
        print(pack({"state": "unavailable", "reason": "Could not access project skill files."}))
        return 5
