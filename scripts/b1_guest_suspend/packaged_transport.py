"""Private same-build engine transport; no upload, acquisition or boot here."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import resource
import stat
import subprocess
import sys
import tarfile

MAX_ENGINE = 64*1024**2
MAX_PACKAGE = 128*1024**2
MAX_TAR = 256*1024**2
# Admission requires an independently reviewed source-guest pass; absent
# this exact record, mode must fail closed before artifact or guest work.
# Authenticated job 161056093911, run 52086824784: 69,940ms actual
# same-cycle stock kernel/logind/QMP, all strict source fixture booleans.
# Exact current PR105 proof after earlier squash cutover; finite FD diagnostic
# held at fd_control_count, not part of this source S3 proof.
REVIEWED_SOURCE_PROOF = {"source_head":"820915660c371baa8ef04244a579c8326a377579",
                         "preview":"5298320e7d6254625255c7f2ee594ef321de41c4",
                         "tree":"6458e99f01622fb1bc7166ab09f051088183d8df","job":161056093911}


# Optional exact merged anchor is only set after an independently verified
# actual integrated build has the same reviewed preview tree. This avoids
# treating a historical source head discarded by cutover as an ancestor.
# No synthetic anchor, no tree-only fallback and no inference from a PR label.
REVIEWED_MERGED_SOURCE_ANCHOR = None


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


def reviewed_source_identity():
    require(REVIEWED_SOURCE_PROOF is not None,"packaged guest mode held pending reviewed real source S3")
    require(type(REVIEWED_SOURCE_PROOF) is dict and set(REVIEWED_SOURCE_PROOF)=={"source_head","preview","tree","job"}
            and all(type(REVIEWED_SOURCE_PROOF[k]) is str and re.fullmatch(r"[0-9a-f]{40}",REVIEWED_SOURCE_PROOF[k]) for k in ("source_head","preview","tree"))
            and type(REVIEWED_SOURCE_PROOF["job"]) is int and REVIEWED_SOURCE_PROOF["job"]>0,
            "invalid reviewed source proof")
    anchor=REVIEWED_MERGED_SOURCE_ANCHOR
    if anchor is None:
        return REVIEWED_SOURCE_PROOF["source_head"],REVIEWED_SOURCE_PROOF["tree"]
    require(type(anchor) is dict and set(anchor)=={"commit","tree","reviewed_preview","actual_job"}
            and all(type(anchor[k]) is str and re.fullmatch(r"[0-9a-f]{40}",anchor[k])
                    for k in ("commit","tree","reviewed_preview"))
            and anchor["tree"]==REVIEWED_SOURCE_PROOF["tree"]
            and anchor["reviewed_preview"]==REVIEWED_SOURCE_PROOF["preview"]
            and type(anchor["actual_job"]) is int and anchor["actual_job"]>0,
            "invalid actual merged reviewed source anchor")
    return anchor["commit"],anchor["tree"]


def create_transport(root, checkout, candidate, tree):
    source_head,source_tree=reviewed_source_identity()
    require(os.environ.get("PB_B1_PACKAGED_SUSPEND_REVIEWED")=="1","packaged guest mode not enabled")
    require(all(re.fullmatch(r"[0-9a-f]{40}",v) for v in (candidate,tree)),"invalid candidate identity")
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
            and os.environ.get("GITHUB_EVENT_NAME")=="pull_request" and os.environ.get("GITHUB_SHA")==candidate,
            "packaged transport requires exact hosted checkout")
    require(root.resolve(strict=True)==root and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            and root.stat().st_uid==os.geteuid() and stat.S_IMODE(root.stat().st_mode)==0o700,"packaged transport requires private runner root")
    actual=subprocess.run(["git","rev-parse","HEAD","HEAD^{tree}"],cwd=checkout,capture_output=True,check=True,timeout=5).stdout.decode("ascii").splitlines()
    require(actual==[candidate,tree],"packaged checkout identity mismatch")
    require(subprocess.run(["git","merge-base","--is-ancestor",source_head,candidate],
                           cwd=checkout,capture_output=True,timeout=5).returncode==0,"reviewed source not in candidate ancestry")
    actual_source_tree=subprocess.run(["git","rev-parse",source_head+"^{tree}"],cwd=checkout,capture_output=True,check=True,timeout=5).stdout.decode("ascii").strip()
    require(actual_source_tree==source_tree,"reviewed source tree mismatch")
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


if __name__=="__main__":
    # Pure exact committed identity export, no artifact, network or guest work.
    require(sys.argv[1:]==["--reviewed-source-identity"],"unexpected transport command")
    print(*reviewed_source_identity())
