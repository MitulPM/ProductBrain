"""Rehearse Debian package lifecycle in GitHub's disposable Linux runner."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys



def dpkg(*args):
    return subprocess.check_output(["sudo", "dpkg", *map(str, args)], text=True, stderr=subprocess.STDOUT)


def package_field(path, field):
    return subprocess.check_output(["dpkg-deb", "-f", str(path), field], text=True).strip()


def offline(executable, phase, profile, identity):
    imports = "import sys; from smoke_linux_draft import invoke; import json; print(json.dumps(invoke(sys.argv[1],sys.argv[2])))"
    env = [f"HOME={profile/'home'}", f"XDG_RUNTIME_DIR={profile/'run'}", f"XDG_DATA_HOME={profile/'data'}",
           f"XDG_CONFIG_HOME={profile/'config'}", f"XDG_CACHE_HOME={profile/'cache'}", "TMPDIR=/tmp",
           f"PYTHONPATH={Path(__file__).resolve().parent}"]
    line = subprocess.check_output(
        ["sudo", "unshare", "--net", "--", "sudo", "-u", identity, "env", *env,
         "dbus-run-session", "--", "xvfb-run", "-a", "env", f"TMPDIR={profile/'tmp'}",
         sys.executable, "-c", imports, executable, phase],
        text=True, timeout=60,
    )
    return json.loads(line.strip().splitlines()[-1])


def main(baseline, candidate, profile):
    assert os.environ.get("GITHUB_ACTIONS") == "true", "Only run on the disposable CI runner."
    assert os.getuid() != 0, "Run as the disposable non-root CI user."
    identity = subprocess.check_output(["id", "-un"], text=True).strip()
    package = package_field(candidate, "Package")
    assert package == package_field(baseline, "Package") == "product-brain"
    assert package_field(candidate, "Architecture") == package_field(baseline, "Architecture") == "amd64"
    deps = package_field(candidate, "Depends")
    assert "libwebkit2gtk-4.1" in deps, deps
    installed_ver = package_field(candidate, "Version")
    preceding_ver = package_field(baseline, "Version")
    subprocess.run(["dpkg", "--compare-versions", preceding_ver, "lt", installed_ver], check=True)
    for name, path in (("baseline", baseline), ("candidate", candidate)):
        print(f"{name}: {path.name} sha256 {sha256(path.read_bytes()).hexdigest()}", flush=True)
    print(Path("/etc/os-release").read_text().splitlines()[0], flush=True)
    listing = subprocess.check_output(["dpkg-deb", "-c", str(candidate)], text=True)
    assert "productbrain-engine" in listing and "notices/DejaVu.txt" in listing and "notices/README.txt" in listing
    # Frontend fonts are embedded by Tauri from the checked Vite output; it
    # is not a CDN dependency or a standalone package member.

    profile.mkdir(mode=0o700)
    for name in ("home", "data", "cache", "config", "run", "tmp"):
        (profile/name).mkdir(mode=0o700)
    marker = profile/"data/.productbrain-draft-smoke"
    marker.write_bytes(b"fixture!\n")
    workspace = profile/"data/org.productbrain.desktop/workspace-v1"
    snapshot = profile/"snapshot.sqlite3"

    try:
        dpkg("-i", baseline)
        executable = shutil.which("productbrain")
        assert executable
        saved = offline(executable, "seed", profile, identity)
        assert saved["state"] == "saved" and saved["revision"] == 1
        path = workspace/"drafts-v1.sqlite3"
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
        before = offline(executable, "reopen", profile, identity)
        assert before["state"] == "focus" and before["focused"]
        # Stop the upgrade in the state dpkg actually exposes after unpack,
        # before configuring. Never kill dpkg while it holds a system lock.
        dpkg("--unpack", candidate)
        status = subprocess.check_output(["dpkg-query", "-W", "-f=${Status}", package], text=True)
        assert status == "install ok unpacked", status
        dpkg("--configure", package)
        assert offline(executable, "reopen", profile, identity) == before
        dpkg("-r", package)
        assert not Path(executable).exists() and path.exists(), (executable, path)
        # Restore into a fresh clone of the disposable workspace database.
        # Keep the preserved original untouched while checking rollback.
        path.rename(path.with_name("retained-drafts-v1.sqlite3"))
        assert not path.with_name(path.name + "-wal").exists()
        shutil.copy2(snapshot, path)
        dpkg("-i", baseline)
        assert offline(executable, "reopen", profile, identity) == before
        assert not (workspace/".productbrain.owner.json").exists()
        print("Installed rehearsal: edit, restart, unpack/configure interruption, update, uninstall preservation and compatible rollback.")
    finally:
        dpkg("-r", package)
        marker.unlink(missing_ok=True)


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
