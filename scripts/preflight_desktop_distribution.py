"""Offline inspection of a reviewed Linux development package; never install or sign."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
from threading import Timer

MAX_DEB = 256 * 1024 * 1024
MAX_PAYLOAD = 512 * 1024 * 1024
TARGETS = ("linux-x64", "windows-x64", "macos-arm64")


class HoldCandidate(Exception):
    """An installer must remain unavailable."""


def checksum(path):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= MAX_DEB:
        raise HoldCandidate("Choose a regular Debian package below 256 MiB.")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def field(tool, path, name):
    result = subprocess.run([tool, "-f", path, name], capture_output=True,
                            timeout=10, check=True, text=True, env={"LC_ALL":"C"})
    return result.stdout.strip()


def elf_x64(binary):
    return (len(binary)>=20 and binary[:7]==b"\x7fELF\x02\x01\x01"
            and int.from_bytes(binary[18:20],"little")==62)


def payload_inventory(tool, path):
    engine = app = launcher = 0
    notices = set()
    notice_directory = None
    payload_size = 0
    seen = set()
    with subprocess.Popen([tool, "--fsys-tarfile", path], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={"LC_ALL":"C"}) as proc:
        watchdog = Timer(18, proc.kill)
        watchdog.start()
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
                for entry in archive:
                    member = PurePosixPath(entry.name)
                    if member.is_absolute() or ".." in member.parts:
                        raise HoldCandidate("Unexpected path in installer; discard this candidate.")
                    payload_size += entry.size
                    if payload_size > MAX_PAYLOAD or len(seen) >= 5000 or member in seen:
                        raise HoldCandidate("Oversized or duplicate package contents; discard this candidate.")
                    seen.add(member)
                    parts = member.parts
                    is_engine = parts[-2:] == ("engine","productbrain-engine")
                    is_app = parts == ("usr","bin","productbrain")
                    if is_engine or is_app:
                        if not entry.isreg() or not entry.mode & 0o111:
                            raise HoldCandidate("Missing executable engine or app; rebuild the package.")
                        with closing(archive.extractfile(entry)) as binary:
                            if not elf_x64(binary.read(20)):
                                raise HoldCandidate("The app or bundled engine is not Linux x86-64; rebuild it.")
                        engine += is_engine
                        app += is_app
                    if parts[:3] == ("usr","share","applications") and member.suffix==".desktop" and entry.isreg():
                        with closing(archive.extractfile(entry)) as desktop:
                            desktop_entry = desktop.read(16385)
                        if len(desktop_entry)<=16384 and re.search(rb"(?m)^Exec=(?:/usr/bin/)?productbrain(?: %\w)?\r?$",desktop_entry):
                            launcher += 1
                    if len(parts)>2 and parts[-2]=="notices" and entry.isreg() and entry.size:
                        if notice_directory not in (None,member.parent):
                            raise HoldCandidate("Multiple notice folders; rebuild the package.")
                        notice_directory = member.parent
                        notices.add(member.name)
            # tarfile stops at the end marker. Drain the remaining fixed padding so
            # dpkg can finish, without extracting anything to disk.
            emitted = 0
            while chunk := proc.stdout.read(65536):
                emitted += len(chunk)
                if emitted>1024*1024:
                    raise HoldCandidate("Unexpected trailing installer data.")
            if proc.wait(timeout=3)!=0:
                raise HoldCandidate("Unreadable package payload; rebuild the package.")
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if (engine,app,launcher)!=(1,1,1):
        raise HoldCandidate("Expected one app, one bundled engine and one desktop launcher.")
    recorded = {"README.txt","ProductBrain-Apache-2.0.txt","DejaVu.txt","Geist-OFL.txt","Newsreader-OFL.txt"}
    if not recorded.issubset(notices):
        raise HoldCandidate("Required ProductBrain and font notices are missing.")
    return len(notices)


def inspect(target, path, expected):
    if target != "linux-x64":
        raise HoldCandidate("This target is withheld. No native package or clean-machine evidence is configured.")
    if not re.fullmatch(r"[0-9a-f]{64}",expected or ""):
        raise HoldCandidate("Supply the SHA-256 from the trusted internal build record.")
    artifact = Path(path).absolute()
    digest = checksum(artifact)
    if digest != expected:
        raise HoldCandidate("The package checksum differs; obtain the reviewed installer again.")
    tool = shutil.which("dpkg-deb")
    if not tool:
        raise HoldCandidate("Inspect the DEB from a Debian-family qualification host.")
    if field(tool,str(artifact),"Package") != "product-brain":
        raise HoldCandidate("Unexpected Debian package name; use the ProductBrain development candidate.")
    if field(tool,str(artifact),"Architecture") != "amd64":
        raise HoldCandidate("Package architecture is not amd64; use a Linux x86-64 candidate.")
    depends = field(tool,str(artifact),"Depends")
    if not re.search(r"(^|,\s*)libwebkit2gtk-4\.1-0(?=\s|,|$)",depends):
        raise HoldCandidate("WebKitGTK 4.1 is not a required dependency; fix package metadata.")
    version = field(tool,str(artifact),"Version")
    if not re.fullmatch(r"[0-9][0-9A-Za-z.+:~\-]{0,63}",version):
        raise HoldCandidate("Missing or unsupported installer version.")
    count = payload_inventory(tool,str(artifact))
    if checksum(artifact)!=digest:
        raise HoldCandidate("Package bytes changed during inspection; discard this result.")
    return {"target":target,"version":version,"package_sha256":digest,"notice_count":count,
            "result":"internal-static-preflight-only","signature":"not-verified","offline_launch":"not-run",
            "clean_machine":"not-run","offer_download":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",choices=TARGETS)
    parser.add_argument("package")
    parser.add_argument("--sha256",required=True)
    args = parser.parse_args()
    try:
        report = inspect(args.target,args.package,args.sha256)
    except (HoldCandidate,OSError,subprocess.SubprocessError,tarfile.TarError) as exc:
        reason = str(exc) if isinstance(exc,HoldCandidate) else "Package could not be inspected; keep this candidate withheld."
        print(json.dumps({"target":args.target,"result":"withheld","reason":reason,"offer_download":False}))
        return 2
    print(json.dumps(report))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
