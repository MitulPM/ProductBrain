"""Read-only, tracked-object candidate inventory; no build, publication, or approval."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tomllib


INPUTS = (
    "desktop/package.json", "desktop/package-lock.json", "desktop/engine-build-linux.txt",
    "desktop/src-tauri/Cargo.toml", "desktop/src-tauri/Cargo.lock", "desktop/src-tauri/tauri.conf.json",
    "desktop/engine-guard/Cargo.lock", "scripts/package_linux_engine.py",
    "desktop/src/generated/operation-examples.ts",
    "scripts/verify_desktop_linux.sh", ".github/workflows/desktop-linux.yml",
    ".github/workflows/repository.yml", "LICENSE", "desktop/notices/README.txt",
)
KNOWN_TRACKED_PROJECTION = "desktop/src/generated/operation-examples.ts"
KNOWN_MEDIA = frozenset({"assets/social-preview.png","desktop/src-tauri/icons/128x128.png"})
BINARY_PRIVATE = frozenset({".zip",".gz",".tar",".tgz",".key",".pem",".p12",".pfx",".db",".sqlite",
                            ".sqlite3",".safetensors",".gguf",".onnx",".npy",".npz",".pt",".pth",".dmp"})
MEDIA = frozenset({".png",".jpg",".jpeg",".gif",".webp",".bmp",".pdf",".mp4",".mov"})
PRIVATE_DIRS = frozenset({"private","private-plans","node_modules","__pycache__", ".cache",
                          "screenshots","models","credentials","target","generated","dist"})
PRIVATE_NAMES = frozenset({".env",".npmrc",".netrc","id_rsa","id_ed25519","credentials.json",
                          "secrets.json","workspace-v1"})


class InventoryWithheld(Exception):
    pass


def git(root, *args):
    # Don't consult replace refs, overrides, personal config or worktree paths.
    env={"PATH":os.defpath,"HOME":"/nonexistent","GIT_CONFIG_GLOBAL":"/dev/null",
         "GIT_CONFIG_NOSYSTEM":"1","GIT_NO_REPLACE_OBJECTS":"1","GIT_OPTIONAL_LOCKS":"0",
         "GIT_TERMINAL_PROMPT":"0","GIT_ALLOW_PROTOCOL":"","LC_ALL":"C"}
    return subprocess.run(["git","-C",str(root),*args],env=env,check=True,
                          capture_output=True,timeout=12).stdout


def file_class(name, mode):
    path=PurePosixPath(name)
    if (path.is_absolute() or ".." in path.parts or any(ord(c)<32 for c in name)
        or mode not in {"100644","100755"}):
        return "unsafe-path-or-object"
    if name==KNOWN_TRACKED_PROJECTION:
        return None
    parts={component.casefold() for component in path.parts}
    basename=path.name.casefold()
    if (parts & (PRIVATE_DIRS|PRIVATE_NAMES) or basename.startswith(".env.")
        or path.suffix.casefold() in BINARY_PRIVATE):
        return "private-or-generated-path"
    if path.suffix.casefold() in MEDIA and name not in KNOWN_MEDIA:
        return "unreviewed-media-path"
    return None


def inventory(root, expected_commit, expected_tree):
    if not all(isinstance(value,str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})",value)
               for value in (expected_commit,expected_tree)):
        raise InventoryWithheld("Supply the exact commit and tree IDs from the internal review.")
    commit=git(root,"rev-parse","--verify",expected_commit+"^{commit}").decode().strip()
    tree=git(root,"rev-parse","--verify",commit+"^{tree}").decode().strip()
    if commit!=expected_commit or tree!=expected_tree:
        raise InventoryWithheld("Candidate commit or tree changed; discard the old inventory.")
    listing=git(root,"ls-tree","-rz","--full-tree",tree)
    if len(listing)>2*1024*1024:
        raise InventoryWithheld("Tracked inventory too large for this preflight.")
    issues={}
    tracked={}
    for record in listing.split(b"\0"):
        if not record:
            continue
        header,path=record.split(b"\t",1)
        try:
            mode,kind,object_id=header.decode("ascii").split()
            name=path.decode("utf-8")
        except (UnicodeError,ValueError):
            raise InventoryWithheld("Unreviewable tracked object encoding.") from None
        reason=file_class(name,mode) or ("non-blob-object" if kind!="blob" else None)
        if reason:
            issues[reason]=issues.get(reason,0)+1
        else:
            tracked[name]=object_id
    if issues:
        # Never echo potentially sensitive filenames or bytes.
        raise InventoryWithheld("Tracked path audit withheld: "+", ".join(
            f"{reason} ({count})" for reason,count in sorted(issues.items())))
    missing=[name for name in INPUTS if name not in tracked]
    if missing:
        raise InventoryWithheld("Required tracked packaging inputs are missing.")
    # Read only the fixed, named packaging inputs by tracked blob, not the checkout.
    if any(int(git(root,"cat-file","-s",tracked[name]))>4*1024*1024 for name in INPUTS):
        raise InventoryWithheld("A fixed packaging input exceeds the review bound.")
    inputs={name:git(root,"cat-file","blob",tracked[name]) for name in INPUTS}
    config=json.loads(inputs["desktop/src-tauri/tauri.conf.json"])
    cargo=tomllib.loads(inputs["desktop/src-tauri/Cargo.toml"].decode())
    app=json.loads(inputs["desktop/package.json"])
    npm=json.loads(inputs["desktop/package-lock.json"])
    config_version=config["version"]
    if {config_version,cargo["package"]["version"],app["version"],npm["version"],npm["packages"][""]["version"]} != {config_version}:
        raise InventoryWithheld("Tracked app, Cargo, and lockfile versions disagree.")
    if not app.get("private") or cargo["package"].get("publish") is not False:
        raise InventoryWithheld("A tracked manifest is no longer private.")
    workflow=inputs[".github/workflows/desktop-linux.yml"].decode()
    pins={}
    for key,pattern in {"python":r"python-version:\s*['\"]?([0-9.]+)",
                        "node":r"node-version:\s*['\"]?([0-9.]+)",
                        "rust":r"rustup toolchain install\s+([0-9.]+)"}.items():
        result=re.findall(pattern,workflow)
        if len(set(result))!=1:
            raise InventoryWithheld("Pinned Linux toolchain changed or cannot be read.")
        pins[key]=result[0]
    if config["bundle"]["targets"] != ["deb"]:
        raise InventoryWithheld("Desktop packaging targets changed; re-review platform evidence.")
    notices=sorted(name for name in tracked if name.startswith("desktop/notices/"))
    python_manifest=any(name in tracked for name in ("pyproject.toml","setup.py"))
    return {"source_commit":commit,"source_tree":tree,"tracked_paths":len(tracked),
        "tracked_inventory_sha256":sha256(listing).hexdigest(),"version":config_version,
        "packaging_inputs_sha256":{name:sha256(data).hexdigest() for name,data in inputs.items()},
        "linux_ci_toolchain_pins":pins,"desktop_targets":["linux-x64-deb-development"],
        "python_wheel_sdist": "manifest-present-not-built" if python_manifest else "blocked-no-root-distribution-manifest",
        "notice_file_count":len(notices),"path_screen":"passed-not-content-or-license-review",
        "approved_version":False,"artifacts_built":False,"sbom_generated":False,"release_qualified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit",required=True)
    parser.add_argument("--tree",required=True)
    args=parser.parse_args()
    try:
        result=inventory(Path(__file__).resolve().parents[1],args.commit,args.tree)
    except InventoryWithheld as exc:
        result={"result":"withheld","reason":str(exc),"release_qualified":False}
    except (subprocess.SubprocessError,OSError,ValueError,KeyError,TypeError):
        result={"result":"withheld","reason":"Candidate objects or packaging inputs are not readable.","release_qualified":False}
    print(json.dumps(result,sort_keys=True,indent=2))
    return 2 if result.get("result")=="withheld" else 0


if __name__=="__main__":
    raise SystemExit(main())
