"""Private bounded native-logind preflight transport contract.

No launch/install/acquisition by import. This is a source-only diagnostic
contract, not an installed or ordinary ProductBrain monitoring capability.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

KIND = "read_only_native_preflight_v1"
CAP = 8 * 1024**2
FIELDS = {"candidate", "tree", "source_sha256", "binary_sha256", "binary_size", "kind"}
SOURCES = (
    "desktop/src-tauri/Cargo.lock",
    "desktop/src-tauri/Cargo.toml",
    "desktop/src-tauri/examples/b1_logind_preflight.rs",
    "desktop/src-tauri/src/trusted_logind.rs",
    "desktop/src-tauri/src/trusted_logind_stage2.rs",
)


class Held(ValueError):
    pass


def require(ok):
    if not ok:
        raise Held("native logind preflight admission held")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_digest(read_blob):
    # read_blob must be the exact commit object reader, never a working tree.
    rows = []
    for path in SOURCES:
        raw = read_blob(path)
        require(type(raw) is bytes and 0 < len(raw) <= 4 * 1024**2)
        rows.append([path, digest(raw)])
    return digest(canonical(rows))


def manifest(raw, expected):
    require(type(raw) is bytes and 0 < len(raw) <= 2048 and digest(raw) == expected)

    def unique(rows):
        value = {}
        for k, v in rows:
            require(k not in value)
            value[k] = v
        return value

    try:
        value = json.loads(raw, object_pairs_hook=unique)
        require(type(value) is dict and set(value) == FIELDS)
        require(all(type(value[k]) is str and re.fullmatch(r"[0-9a-f]{40}", value[k])
                    for k in ("candidate", "tree")))
        require(all(type(value[k]) is str and re.fullmatch(r"[0-9a-f]{64}", value[k])
                    for k in ("source_sha256", "binary_sha256")))
        require(type(value["binary_size"]) is int and 0 < value["binary_size"] <= CAP
                and value["kind"] == KIND and raw == canonical(value))
        return value
    except (UnicodeError, TypeError, ValueError, KeyError, OverflowError):
        raise Held("native logind manifest held") from None


def bind_binary(path, expected, size, *, owner):
    # The caller additionally verifies the stock read-only block/mount and
    # root-owned ancestry. Check the open inode before and after streaming.
    require(type(size) is int and 0 < size <= CAP)
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == owner and before.st_nlink == 1
                and before.st_size == size and before.st_mode & 0o022 == 0)
        with os.fdopen(os.dup(fd), "rb") as stream:
            data = stream.read(CAP + 1)
        after = os.fstat(fd)
        fresh = path.lstat()
        identity = lambda item: (item.st_dev, item.st_ino, item.st_size,
                                 item.st_uid, item.st_nlink, item.st_mode, item.st_mtime_ns, item.st_ctime_ns)
        require(identity(before) == identity(after) == identity(fresh) and len(data) == size
                and digest(data) == expected)
        # ELF64 little-endian AMD64, no shell/shebang preflight accepted.
        require(len(data) >= 64 and data[:6] == b"\x7fELF\x02\x01"
                and int.from_bytes(data[18:20], "little") == 62)
        return data
    finally:
        os.close(fd)


def result(returncode, stdout, stderr, *, group_terminal, cleanup_complete):
    require(type(returncode) is int and returncode == 0
            and stdout == b"PB_GIO_PREFLIGHT=read_only_closed\n" and stderr == b""
            and group_terminal is True and cleanup_complete is True)
    return {"state": "read_only_native_preflight_closed", "actual_read_only": True,
            "inhibitor_acquired": False, "monitoring_enabled": False, "qualifies_product": False}


def delay_result(returncode, stdout, stderr, *, group_terminal, cleanup_complete):
    require(type(returncode) is int and returncode == 0
            and stdout == b"PB_GIO_DELAY=no_work_lease_closed\n" and stderr == b""
            and group_terminal is True and cleanup_complete is True)
    return {"state":"no_work_native_delay_lease_closed", "actual_read_only":True,
            "inhibitor_acquired":True,"inhibitor_released":True,"monitoring_enabled":False,
            "owner_worker_exercised":False,"sleep_exercised":False,"qualifies_product":False}


def create_iso(root, checkout, candidate, tree):
    """Prepare only an exact already-built native example; no VM or network.

    A later reviewed draft-only caller must validate current same-job build,
    an authenticated source-guest proof and remaining budget before invocation.
    """
    # Import existing guarded host contract, no duplicate weaker scope.
    import subprocess
    if __package__:
        from .host import guard
    else:
        from host import guard
    require(os.environ.get("PB_B1_NATIVE_GIO_PREFLIGHT_REVIEWED") == "1"
            and os.environ.get("PB_OPTIONAL_MANDATORY_OUTCOME") == "success")
    guard()
    root, checkout = Path(root), Path(checkout)
    require(root.resolve(strict=True) == root
            and root.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            and root.stat().st_uid == os.geteuid() and stat.S_IMODE(root.stat().st_mode) == 0o700)
    require(checkout.resolve(strict=True) == checkout)
    require(os.environ["GITHUB_SHA"] == candidate and all(re.fullmatch(r"[0-9a-f]{40}", identity)
            for identity in (candidate,tree)))

    def run(args, timeout=15):
        return subprocess.run(args,cwd=checkout,capture_output=True,check=True,timeout=timeout).stdout
    require(run(["git","rev-parse","HEAD","HEAD^{tree}"]).decode("ascii").splitlines() == [candidate,tree])
    # Single reviewed source identity shared with ordinary packaged proof.
    # Guest imports this module without importing host-only code.
    if __package__:
        from .packaged_transport import reviewed_source_identity
    else:
        from packaged_transport import reviewed_source_identity
    reviewed,reviewed_tree=reviewed_source_identity()
    run(["git","merge-base","--is-ancestor",reviewed,candidate])
    require(run(["git","rev-parse",reviewed+"^{tree}"]).decode("ascii").strip()==reviewed_tree)
    source = source_digest(lambda path: run(["git","show",candidate+":"+path]))
    # Actual same-job offline compiler receipt and single-link sealed copy,
    # never trust arbitrary Cargo convenience hardlinks as transport inputs.
    if __package__:
        from .native_logind_compile import validate,exact_source,cargo_example_bytes,path_root
    else:
        from native_logind_compile import validate,exact_source,cargo_example_bytes,path_root
    require(exact_source(candidate)==source)
    compiled=cargo_example_bytes(checkout);sha=digest(compiled)
    validate(os.environ.get("PB_B1_NATIVE_GIO_COMPILE_RECEIPT_SHA"),candidate,tree,source,sha,len(compiled))
    binary=path_root()/"native-preflight"
    require(stat.S_IMODE(binary.lstat().st_mode)==0o400)
    data=bind_binary(binary,sha,len(compiled),owner=os.geteuid())
    require(data==compiled)
    row = {"candidate":candidate,"tree":tree,"source_sha256":source,"binary_sha256":sha,
           "binary_size":len(data),"kind":KIND}
    raw = canonical(row)
    require(manifest(raw,digest(raw)) == row)
    transfer = root/"native-logind-transfer"
    transfer.mkdir(mode=0o700)
    for target,content in ((transfer/"manifest.json",raw),(transfer/"native-preflight",data)):
        with target.open("xb") as handle:
            handle.write(content)
        target.chmod(0o400)
    iso = root/"native-logind.iso"
    # Rationalized Rock Ridge publishes root-owned, read-only ISO entries.
    run(["genisoimage","-quiet","-r","-V","PBGIONATIVE","-o",str(iso),str(transfer)],30)
    meta = iso.lstat()
    require(iso.resolve(strict=True)==iso and stat.S_ISREG(meta.st_mode) and meta.st_nlink==1
            and meta.st_uid==os.geteuid() and 0<meta.st_size<=CAP+1024**2)
    def iso_read(*args):return run(["isoinfo","-R","-i",str(iso),*args],20)
    require(re.search(rb"(?im)^Volume id: PBGIONATIVE\s*$",iso_read("-d")) is not None)
    require(sorted(iso_read("-f").splitlines())==[b"/manifest.json",b"/native-preflight"])
    require(iso_read("-x","/manifest.json")==raw and iso_read("-x","/native-preflight")==data)
    iso.chmod(0o400)
    return row,digest(raw)
