"""Private read-only GIO guest probe, not wired into app or CI.

Call only from the separately verified signed disposable-guest controller.
There is no CLI entry and no host-facing launch here.
"""
import os
from pathlib import Path
import re
import resource
import signal
import stat
import subprocess

if __package__:
    from .native_logind_transport import bind_binary, digest, manifest, require, result, delay_result
else:
    from native_logind_transport import bind_binary, digest, manifest, require, result, delay_result

SERIAL = "ProductBrain-B1-Suspend-Guest ds=nocloud"
ROOT = Path("/run/pb-b1-gio-preflight")
EXEC = Path("/opt/pb-b1-gio-preflight")
UID = 65534
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C"}
ATTESTATION = (SERIAL + "\nread_only_native_preflight\n").encode("ascii")


def command(args, timeout=5):
    return subprocess.run(args, env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
                          check=True, timeout=timeout).stdout


def root_directory(path):
    info = path.lstat()
    require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
            and info.st_uid == info.st_gid == 0 and info.st_mode & 0o022 == 0)
    return info.st_dev, info.st_ino


def require_guest():
    require(Path(__file__).resolve() == Path("/run/pb-suspend-preview/native_logind_guest.py"))
    require(os.getuid() == os.geteuid() == 0)
    require(Path("/sys/class/dmi/id/product_serial").read_text().strip() == SERIAL)
    require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"})
    require(command(["/usr/bin/systemd-detect-virt", "--vm"]).strip() == b"qemu")
    for path in (Path("/"), ROOT.parent, EXEC.parent):
        root_directory(path)


def safe_manifest(path, expected):
    info = path.lstat()
    require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
            and info.st_uid == 0 and info.st_nlink == 1 and info.st_mode & 0o022 == 0
            and 0 < info.st_size <= 2048)
    return manifest(path.read_bytes(), expected)


def mounted_private_iso(media):
    device = Path("/dev/disk/by-label/PBGIONATIVE").resolve(strict=True)
    require(re.fullmatch(r"/dev/vd[b-z]", str(device)) and stat.S_ISBLK(device.stat().st_mode))
    require(command(["/usr/sbin/blockdev", "--getro", str(device)]).strip() == b"1")
    command(["/usr/bin/mount", "-t", "iso9660", "-o", "ro,nodev,nosuid,noexec", str(device), str(media)], 10)
    return device


def check_mount(media, device):
    rows = [line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()]
    matches = [row for row in rows if len(row) > 9 and row[4] == str(media)]
    require(len(matches) == 1)
    row = matches[0]
    separator = row.index("-")
    require({"ro", "nodev", "nosuid", "noexec"} <= set(row[5].split(","))
            and row[separator+1] == "iso9660" and row[separator+2] == str(device))


def terminal_group(pid):
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    return False


def private_write(path, data, mode):
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    path.chmod(mode)


# Independent future opt-in. Existing actual read-only receipt is unchanged.
REVIEWED_NO_WORK_DELAY=True
DELAY_ATTESTATION=(SERIAL+"\nno_work_delay_native_probe\n").encode("ascii")


def run(expected, candidate, tree, exact_source, *, delay=False, prior=None, reviewed=False):
    # Guard must execute before any creation, mount or system call directed
    # at the guest's actual bus. Root marker is a guest-only internal receipt.
    require_guest()
    require(type(delay) is bool)
    if delay:
        require(REVIEWED_NO_WORK_DELAY and reviewed is True and type(prior) is dict)
        previous={"state":"read_only_native_preflight_closed","actual_read_only":True,
            "inhibitor_acquired":False,"monitoring_enabled":False,"qualifies_product":False,
            "candidate":candidate,"tree":tree,"manifest_sha256":expected,
            "binary_sha256":prior.get("binary_sha256"),"source_sha256":exact_source}
        require(prior==previous and all(type(prior[key]) is type(value) for key,value in previous.items())
                and type(prior["binary_sha256"]) is str and re.fullmatch(r"[0-9a-f]{64}",prior["binary_sha256"]))
    else:require(prior is None and reviewed is False)
    require(all(isinstance(value, str) and re.fullmatch(pattern, value) for value, pattern in (
        (expected, r"[0-9a-f]{64}"), (candidate, r"[0-9a-f]{40}"),
        (tree, r"[0-9a-f]{40}"), (exact_source, r"[0-9a-f]{64}"))))
    ROOT.mkdir(mode=0o755)
    ROOT.chmod(0o755)
    root_identity = root_directory(ROOT)
    exec_identity = None
    mounted = False
    process = None
    group_terminal = False
    media = ROOT/"media"
    output = ROOT/"stdout"
    error = ROOT/"stderr"
    binary = EXEC/"native-preflight"
    marker = ROOT/"admission"
    cleanup = False
    stdout = stderr = b""
    returncode = -1
    try:
        EXEC.mkdir(mode=0o755)
        EXEC.chmod(0o755)
        exec_identity = root_directory(EXEC)
        media.mkdir(mode=0o700)
        device = mounted_private_iso(media)
        mounted = True
        check_mount(media, device)
        require({p.name for p in media.iterdir()} == {"manifest.json", "native-preflight"})
        row = safe_manifest(media/"manifest.json", expected)
        require((row["candidate"], row["tree"], row["source_sha256"]) == (candidate, tree, exact_source))
        data = bind_binary(media/"native-preflight", row["binary_sha256"], row["binary_size"], owner=0)
        private_write(binary, data, 0o555)
        require(bind_binary(binary, row["binary_sha256"], row["binary_size"], owner=0) == data)
        command(["/usr/bin/umount", str(media)], 10)
        mounted = False
        media.rmdir()
        require(not any(len(line.split()) > 4 and line.split()[4] == str(media)
                        for line in Path("/proc/self/mountinfo").read_text().splitlines()))
        if delay:require(row["binary_sha256"]==prior["binary_sha256"])
        private_write(marker, DELAY_ATTESTATION if delay else ATTESTATION, 0o444)
        # Cap both outputs. No raw bus data leaves the disposable controller.
        def cap():
            resource.setrlimit(resource.RLIMIT_FSIZE, (4096,4096))
        with output.open("xb") as out, error.open("xb") as err:
            process = subprocess.Popen([str(binary)], cwd=ROOT, env=ENV,
                stdin=subprocess.DEVNULL, stdout=out, stderr=err, user=UID, group=UID,
                extra_groups=[], umask=0o077, start_new_session=True, preexec_fn=cap)
            returncode = process.wait(timeout=25)
        group_terminal = terminal_group(process.pid)
        require(group_terminal)
        require(output.stat().st_size <= 4096 and error.stat().st_size <= 4096)
        stdout, stderr = output.read_bytes(), error.read_bytes()
    finally:
        # On any unknown process state or failed unmount, leave owned private
        # guest paths for VM teardown; forced cleanup can never be success.
        if process is not None and not group_terminal:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        if mounted:
            command(["/usr/bin/umount", str(media)], 10)
            mounted = False
        if process is None or group_terminal:
            require(root_directory(ROOT) == root_identity)
            if media.exists():
                media.rmdir()
            for path in (marker, output, error):
                if path.exists():
                    path.unlink()
            if exec_identity is not None:
                require(root_directory(EXEC) == exec_identity)
                if binary.exists():
                    binary.unlink()
                EXEC.rmdir()
            ROOT.rmdir()
            cleanup = True
    return {**(delay_result if delay else result)(returncode,stdout,stderr,group_terminal=group_terminal,cleanup_complete=cleanup),
            "candidate": candidate, "tree": tree, "manifest_sha256": expected,
            "binary_sha256": row["binary_sha256"], "source_sha256": exact_source}
