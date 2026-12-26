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
from tempfile import TemporaryDirectory

# dpkg 1.21 and newer Ubuntu dpkg use different exact preinst failure wording.
# All independent nonzero, explicit guard message, no payload and status tests remain mandatory.
DPKG_PREINST_DENIAL_PATTERN = (r"^ *new product-brain package (pre-installation script subprocess returned error exit status 1"
                              r"|preinst maintainer script subprocess failed with exit status 1)$")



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


def file_digest(path):
    with Path(path).open("rb") as stream:
        from hashlib import file_digest as digest
        return digest(stream, "sha256").hexdigest()


def qualify_packaged_capacity_guard(candidate, listing):
    # The actual package content bound covers the pre-install conservative
    # reserve. Do not qualify a future larger or differently placed payload.
    payload_bytes = 0
    for line in listing.splitlines():
        fields = line.split(maxsplit=5)
        assert len(fields) == 6 and fields[2].isdigit(), "Unexpected package listing."
        size = int(fields[2])
        if fields[0].startswith("-"):
            # dpkg-deb versions display relative archive paths with or
            # without a leading "./". Strip only that exact presentation
            # prefix; reject absolute paths, dot components and traversal.
            path = fields[5].removeprefix("./")
            assert (path.startswith(("usr/bin/", "usr/lib/ProductBrain/", "usr/share/"))
                    and all(part not in {"", ".", ".."} for part in path.split("/"))), ("Payload outside pre-install checked roots: " + fields[5])
        payload_bytes += size
    assert 0 < payload_bytes <= 512 * 1024 * 1024, "Reassess capacity guard for changed package size."
    with TemporaryDirectory(prefix="pb-package-control-", dir=candidate.parent) as folder:
        subprocess.run(["dpkg-deb","-e",str(candidate),folder],check=True,timeout=15)
        expected=Path(__file__).resolve().parents[1]/"desktop/src-tauri/linux/preinst.sh"
        packaged=Path(folder)/"preinst"
        assert packaged.is_file() and packaged.read_bytes()==expected.read_bytes(), "Candidate lacks the exact capacity guard."
        assert packaged.stat().st_mode & 0o111, "Packaged pre-install guard is not executable."


def qualify_low_disk(candidate, target):
    """Real small filesystem, separate dpkg root inside a private mount namespace.

    The baseline installed outside this fixture is not being filled, mounted
    over or upgraded. The exact candidate must abort before any payload write.
    """
    runner_temp=os.environ.get("RUNNER_TEMP")
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.getuid()!=0 and runner_temp, "Hosted disposable qualification only."
    expected_root=Path(runner_temp).resolve(strict=True)/"prb013-install"
    assert target==expected_root/"low-capacity-package-root" and candidate==expected_root/"candidate.deb", "Unexpected low-space qualification root."
    target.mkdir(mode=0o700)
    rehearsal = r"""
        set -eu
        root="$1"
        package="$2"
        mount -t tmpfs -o size=16m,mode=0700,nosuid,nodev tmpfs "$root"
        trap 'umount "$root"' EXIT
        mkdir -p "$root/usr/bin" "$root/usr/lib" "$root/usr/share" "$root/var/lib/dpkg" "$root/var/log"
        : > "$root/var/lib/dpkg/status"
        /usr/bin/df -k --output=avail -- "$root/usr/bin"
        # Only this package and its read-only preinst can run. DPKG_ROOT is
        # provided by dpkg when using the explicit isolated chrootless root.
        if LC_ALL=C /usr/bin/timeout --kill-after=5s 35s /usr/bin/dpkg --root="$root" --force-script-chrootless --log="$root/var/log/dpkg.log" \
             --unpack "$package" >"$root/denial.log" 2>&1; then
            cat "$root/denial.log"; echo "Low-capacity package unexpectedly unpacked" >&2; exit 1
        fi
        cat "$root/denial.log"
        grep -F "ProductBrain installer withheld: insufficient free space." "$root/denial.log"
        grep -E "$3" "$root/denial.log"
        test ! -e "$root/usr/bin/productbrain"
        test ! -e "$root/usr/lib/ProductBrain"
        test -z "$(find "$root/usr" -type f -print -quit)"
        ! grep -Eq '^Status: install ok (installed|unpacked)$' "$root/var/lib/dpkg/status"
    """
    try:
        output=subprocess.check_output(["sudo","unshare","--mount","--propagation","private","--","/bin/sh","-c",
                                        rehearsal,"pb-low-disk",str(target),str(candidate),DPKG_PREINST_DENIAL_PATTERN],text=True,
                                       stderr=subprocess.STDOUT,timeout=60)
        print(output,flush=True)
    except subprocess.CalledProcessError as exc:
        print(exc.output,flush=True)
        raise
    finally:
        # The mount is private and reaped with the child. Only remove our
        # empty, owned mountpoint; never recursively remove an unknown path.
        target.rmdir()


def run_required_adapter_revert(proof, argv):
    # Missing input is the only safe independent failure to collect: no
    # transfer is attempted, and the caller must still return nonzero.
    # A malformed or broken-link input is not absence; verify it strictly.
    if not os.path.lexists(proof):
        print("FAIL: Required ordinary draft-adapter proof was not staged.",flush=True)
        return False
    subprocess.run(argv,check=True,timeout=60)
    return True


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
    qualify_packaged_capacity_guard(candidate,listing)
    # Frontend fonts are embedded by Tauri from the checked Vite output; it
    # is not a CDN dependency or a standalone package member.

    profile.mkdir(mode=0o700)
    for name in ("home", "data", "cache", "config", "run", "tmp"):
        (profile/name).mkdir(mode=0o700)
    marker = profile/"data/.productbrain-draft-smoke"
    marker.write_bytes(b"fixture!\n")
    workspace = profile/"data/org.productbrain.desktop/workspace-v1"
    snapshot = profile/"snapshot.sqlite3"

    missing_adapter_proof = False
    try:
        dpkg("-i", baseline)
        if os.environ.get("PB_ORDINARY_BASELINE_GUI_SMOKE")=="1":
            predecessor="802a99fdd15b4e1ed4e310c5ee612fdfa295b3ab"
            repo=Path(__file__).resolve().parents[1]
            for relative,blob in (("engine/python/draft_api.py","926582ffe6c180a75a4700b99d783616178907c9"),
                                  ("engine/python/draft_store.py","30af3d6626ae14c4f8155e795c267fcafa77db76")):
                assert subprocess.check_output(["git","rev-parse",predecessor+":"+relative],cwd=repo,text=True).strip()==blob
                assert subprocess.check_output(["git","hash-object",relative],cwd=repo,text=True).strip()!=blob
            engines=[Path(line) for line in subprocess.check_output(["dpkg","-L",package],text=True).splitlines()
                     if line.endswith("/productbrain-engine")]
            assert len(engines)==1 and engines[0].is_file() and os.access(engines[0],os.X_OK)
            assert subprocess.check_output(["dpkg-query","-W","-f=${Version}",package],text=True)==preceding_ver
            extracted=baseline.parent/"baseline-tree"/engines[0].relative_to("/")
            assert extracted.is_file()
            assert file_digest(engines[0])==file_digest(extracted)

            temp=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            proof=temp/"PB ordinary GUI"/"home"/"draft-adapter-revert-proof"
            # Earlier ordinary failure may leave the exact export absent.
            # Do not invent input or run the transfer on anything else. The
            # independently owned fresh rollback workspace can still prove
            # capacity and lifecycle, but the mandatory adapter gate remains
            # failed. Any present malformed proof still fails immediately.
            missing_adapter_proof = not run_required_adapter_revert(proof,["sudo","unshare","--net","--","sudo","-u",identity,
                "env","GITHUB_ACTIONS=true","RUNNER_TEMP="+str(temp),"PYTHONDONTWRITEBYTECODE=1",sys.executable,
                str(repo/"scripts/smoke_linux_draft_adapter_revert.py"),str(proof),str(profile.parent),str(engines[0])])
        executable = shutil.which("productbrain")
        assert executable
        saved = offline(executable, "seed", profile, identity)
        assert saved["state"] == "saved" and saved["revision"] == 1
        path = workspace/"drafts-v1.sqlite3"
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
        before = offline(executable, "reopen", profile, identity)
        assert before["state"] == "focus" and before["focused"]
        # Actual baseline is installed and a used disposable workspace is
        # closed. Simulate the exact candidate on a bounded filesystem, not
        # by allocating blocks on the runner's real installation filesystem.
        baseline_binary=file_digest(executable)
        preserved={file.name:file_digest(file) for file in workspace.glob("*.sqlite3")}
        assert path.name in preserved and not (workspace/".productbrain.owner.json").exists()
        saved_snapshot=file_digest(snapshot)
        qualify_low_disk(candidate,profile.parent/"low-capacity-package-root")
        assert subprocess.check_output(["dpkg-query","-W","-f=${Version}",package],text=True)==preceding_ver
        assert file_digest(executable)==baseline_binary
        assert {file.name:file_digest(file) for file in workspace.glob("*.sqlite3")}==preserved
        assert file_digest(snapshot)==saved_snapshot
        assert offline(executable,"reopen",profile,identity)==before
        assert {file.name:file_digest(file) for file in workspace.glob("*.sqlite3")}==preserved
        assert not (workspace/".productbrain.owner.json").exists()
        print("PRODUCTBRAIN_INSTALLED_LOW_DISK_WORKSPACE_PRESERVED_PASS",flush=True)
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
    # Distinct nonzero status only after independent reinstall/rollback and
    # cleanup passed. The shell still requires the adapter marker to succeed.
    return 23 if missing_adapter_proof else 0


if __name__ == "__main__":
    raise SystemExit(main(*(Path(arg).resolve() for arg in sys.argv[1:])))
