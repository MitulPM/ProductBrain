"""Private same-build engine transport; no upload, acquisition or boot here."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import resource
import stat
import subprocess
import tarfile

MAX_ENGINE = 64*1024**2
MAX_PACKAGE = 128*1024**2
MAX_TAR = 256*1024**2
# Admission requires an independently reviewed source-guest pass; absent
# this exact record, mode must fail closed before artifact or guest work.
# Authenticated job 160896400928, run 52036912098: 69,469ms actual
# same-cycle stock kernel/logind/QMP and all strict source fixture booleans;
# optional private broker control remained held (not part of this proof).
REVIEWED_SOURCE_PROOF = {"source_head":"6a9d429ebf8699477213ab4d1796a44f2bc6bd7f",
                         "preview":"6ce8b2de54cf203513f0442954aeb35ec9caee99",
                         "tree":"a4ec2b38410eba2e285e90e56cc5a266230b8283","job":160896400928}


def require(ok, message):
    if not ok:raise RuntimeError(message)


def digest(path):
    with path.open("rb") as file:return hashlib.file_digest(file,"sha256").hexdigest()


def bounded_file(path, limit):
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode) and info.st_nlink==1
            and info.st_uid==os.geteuid() and not stat.S_IMODE(info.st_mode)&0o022 and 0<info.st_size<=limit,"untrusted local build artifact")
    return info.st_size


def extract_engine(tar_path, destination):
    # Never extract a package tree or interpret maintainer scripts. Only stream
    # the sole regular file with the exact installed engine resource suffix.
    matches=[]
    with tarfile.open(tar_path,"r:") as package:
        for member in package:
            path=PurePosixPath(member.name)
            require(not path.is_absolute() and ".." not in path.parts,"unsafe package member")
            if path.name=="productbrain-engine":
                matches.append(member)
        require(len(matches)==1,"sole packaged engine unavailable")
        member=matches[0];path=PurePosixPath(member.name)
        require(path.parent.name=="engine" and member.isreg() and member.mode&0o111 and 0<member.size<=MAX_ENGINE,
                "unexpected packaged engine member")
        with package.extractfile(member) as source, destination.open("xb") as target:
            data=source.read(MAX_ENGINE+1)
            require(len(data)==member.size,"packaged engine size mismatch")
            target.write(data)
    destination.chmod(0o400)
    return digest(destination),member.size


def create_transport(root, checkout, candidate, tree):
    require(REVIEWED_SOURCE_PROOF is not None,"packaged guest mode held pending reviewed real source S3")
    require(os.environ.get("PB_B1_PACKAGED_SUSPEND_REVIEWED")=="1","packaged guest mode not enabled")
    require(type(REVIEWED_SOURCE_PROOF) is dict and set(REVIEWED_SOURCE_PROOF)=={"source_head","preview","tree","job"}
            and all(type(REVIEWED_SOURCE_PROOF[k]) is str and re.fullmatch(r"[0-9a-f]{40}",REVIEWED_SOURCE_PROOF[k]) for k in ("source_head","preview","tree"))
            and type(REVIEWED_SOURCE_PROOF["job"]) is int and REVIEWED_SOURCE_PROOF["job"]>0,
            "invalid reviewed source proof")
    require(all(re.fullmatch(r"[0-9a-f]{40}",v) for v in (candidate,tree)),"invalid candidate identity")
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
            and os.environ.get("GITHUB_EVENT_NAME")=="pull_request" and os.environ.get("GITHUB_SHA")==candidate,
            "packaged transport requires exact hosted checkout")
    require(root.resolve(strict=True)==root and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            and root.stat().st_uid==os.geteuid() and stat.S_IMODE(root.stat().st_mode)==0o700,"packaged transport requires private runner root")
    actual=subprocess.run(["git","rev-parse","HEAD","HEAD^{tree}"],cwd=checkout,capture_output=True,check=True,timeout=5).stdout.decode("ascii").splitlines()
    require(actual==[candidate,tree],"packaged checkout identity mismatch")
    require(subprocess.run(["git","merge-base","--is-ancestor",REVIEWED_SOURCE_PROOF["source_head"],candidate],
                           cwd=checkout,capture_output=True,timeout=5).returncode==0,"reviewed source not in candidate ancestry")
    source_tree=subprocess.run(["git","rev-parse",REVIEWED_SOURCE_PROOF["source_head"]+"^{tree}"],cwd=checkout,capture_output=True,check=True,timeout=5).stdout.decode("ascii").strip()
    require(source_tree==REVIEWED_SOURCE_PROOF["tree"],"reviewed source tree mismatch")
    packages=list((checkout/"desktop/src-tauri/target").glob("**/bundle/deb/*.deb"))
    require(len(packages)==1,"same-build sole candidate package unavailable")
    package=packages[0];bounded_file(package,MAX_PACKAGE)
    # Actual mandatory installer/rollback script retains the exact candidate
    # it used in this runner directory; match it to the local build artifact.
    installed_candidate=Path(os.environ["RUNNER_TEMP"]).resolve()/"prb013-install/candidate.deb"
    bounded_file(installed_candidate,MAX_PACKAGE)
    require(digest(installed_candidate)==digest(package),"mandatory candidate package mismatch")
    generated=checkout/"desktop/src-tauri/generated/productbrain-engine"
    bounded_file(generated,MAX_ENGINE)
    control=subprocess.run(["dpkg-deb","-f",str(package),"Package","Version","Architecture"],
                           capture_output=True,timeout=10,check=True).stdout.decode("ascii").splitlines()
    require(control==["Package: product-brain","Version: 0.0.3","Architecture: amd64"],"unexpected candidate package metadata")
    package_sha=digest(package);generated_sha=digest(generated)
    data=root/"engine-transfer";data.mkdir(mode=0o700)
    tar_path=root/"package-data.tar"
    def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(MAX_TAR,MAX_TAR))
    with tar_path.open("xb") as output:
        subprocess.run(["dpkg-deb","--fsys-tarfile",str(package)],stdout=output,stderr=subprocess.DEVNULL,
                       timeout=30,check=True,preexec_fn=cap)
    engine_sha,size=extract_engine(tar_path,data/"productbrain-engine");tar_path.unlink()
    require(engine_sha==generated_sha==digest(generated) and package_sha==digest(package),"same-build engine mismatch")
    manifest={"candidate":candidate,"tree":tree,"package_sha256":package_sha,"engine_sha256":engine_sha,
              "engine_size":size,"package":"product-brain","version":"0.0.3","architecture":"amd64"}
    raw=json.dumps(manifest,sort_keys=True,separators=(",",":")).encode("ascii")
    (data/"manifest.json").write_bytes(raw);(data/"manifest.json").chmod(0o400)
    iso=root/"engine.iso"
    subprocess.run(["genisoimage","-quiet","-R","-V","PBENGINE","-o",str(iso),str(data)],
                   capture_output=True,timeout=30,check=True)
    bounded_file(iso,MAX_ENGINE+4*1024**2)
    def info(*args):return subprocess.run(["isoinfo","-R","-i",str(iso),*args],capture_output=True,timeout=20,check=True).stdout
    require(re.search(rb"(?im)^Volume id: PBENGINE\s*$",info("-d")) is not None,"engine ISO label mismatch")
    require(sorted(info("-f").splitlines())==[b"/manifest.json",b"/productbrain-engine"],"engine ISO inventory mismatch")
    require(info("-x","/manifest.json")==raw and hashlib.sha256(info("-x","/productbrain-engine")).hexdigest()==engine_sha,
            "engine ISO exact content mismatch")
    iso.chmod(0o400)
    return manifest,hashlib.sha256(raw).hexdigest()
