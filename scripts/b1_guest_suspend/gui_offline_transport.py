"""Private host-side stock dependency closure for a future GUI guest.

Not wired into CI. No install, upload, external acquisition or launch by
import. Actual APT/VM qualification is still required. The status used by APT is read directly from the authenticated signed
image; the actual guest independently checks exact bytes before changes.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import resource
import shutil
import stat
import subprocess
import tarfile
from datetime import datetime, timezone

if __package__:
    from .gui_offline_bundle import *
else:
    from gui_offline_bundle import *
from collections import defaultdict
URLS={"noble":"https://archive.ubuntu.com/ubuntu","noble-updates":"https://archive.ubuntu.com/ubuntu","noble-security":"https://security.ubuntu.com/ubuntu"}
SOLVER_FIELDS=("Provides","Depends","Pre-Depends","Conflicts","Breaks","Replaces","Multi-Arch","Essential","Priority")
ARCH_SUFFIXES=(".lz4",".gz",".xz","")
MAX_TAR=256*1024**2


def command(args,env,timeout=20):
    return subprocess.run(args,capture_output=True,check=True,timeout=timeout,env=env).stdout


def bounded_output(args,output,env,limit,timeout):
    def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(limit,limit))
    with output.open("xb") as fp:
        subprocess.run(args,stdout=fp,stderr=subprocess.DEVNULL,timeout=timeout,
                       check=True,preexec_fn=cap,env=env)
    digest(output,limit)


def package_metadata(path,env):
    raw=command(["/usr/bin/dpkg-deb","-f",str(path),"Package","Version","Architecture","Installed-Size","Depends","Pre-Depends"],env)
    entries=list(deb822(raw));require(len(entries)==1)
    row=entries[0];key=identity(row);require(row["Installed-Size"].isdigit())
    return key,int(row["Installed-Size"])


def archive_identity(path,temporary,env):
    tar=temporary/"candidate-data.tar"
    bounded_output(["/usr/bin/dpkg-deb","--fsys-tarfile",str(path)],tar,env,MAX_TAR,30)
    engine=[];binary=[]
    try:
        with tarfile.open(tar,"r:") as stream:
            for member in stream:
                name=PurePosixPath(member.name)
                require(not name.is_absolute() and ".." not in name.parts)
                if name.name!="productbrain-engine" and name!=PurePosixPath("usr/bin/productbrain"):continue
                require(member.isreg() and member.mode&0o111 and 0<member.size<=MAX_PACKAGE)
                if name.name=="productbrain-engine":require(name.parent.name=="engine")
                with stream.extractfile(member) as fp:value=(hashlib.file_digest(fp,"sha256").hexdigest(),member.size)
                (engine if name.name=="productbrain-engine" else binary).append(value)
        require(len(engine)==len(binary)==1)
        return engine[0],binary[0]
    finally:tar.unlink()


def solver_hint(baseline,metadata):
    """Deterministic hint from authenticated image versions, not guest status."""
    rows=[]
    for name,(version,arch) in sorted(baseline.items()):
        choices=[row for key,row in metadata.items() if key[:2]==(name,version) and (arch is None or key[2]==arch)]
        require(len({row["Architecture"] for row in choices})<=1)
        source=choices[0] if choices else {}
        fields={"Package":name,"Status":"install ok installed","Version":version,"Architecture":source.get("Architecture",arch or "amd64")}
        for key in SOLVER_FIELDS:
            if key in source:
                require("\n" not in source[key]);fields[key]=source[key]
        rows.append("\n".join(key+": "+value for key,value in fields.items()))
    return "\n\n".join(rows)+"\n\n"


def fresh_solver_plan(raw,baseline,metadata,candidate):
    require(type(raw) is bytes and len(raw)<=1024**2)
    out={}
    for line in raw.decode("utf-8","strict").splitlines():
        if line.startswith(("Remv ","Purg ")):raise Held("solver planned removal")
        if not line.startswith("Inst "):continue
        match=re.fullmatch(r"Inst ([a-z0-9+.-]+)(?::(amd64|all))? \(([^ )]+)(?: [^)]*)?\)(?: \[[^]]*\])?",line)
        require(match is not None)
        name,arch,version=match.groups();require(name not in baseline and name not in out)
        if candidate is not None and name==candidate[0]:
            require(version==candidate[1] and arch in (None,candidate[2]));out[name]=candidate;continue
        choices=[k for k in metadata if k[:2]==(name,version) and (arch is None or k[2]==arch)]
        require(len(choices)==1);out[name]=choices[0]
    require(REQUIRED_TOOLS<=set(out)|set(baseline))
    if candidate is None:require(0<len(out)<=MAX_PACKAGES)
    else:require(out.get(candidate[0])==candidate and 1<len(out)<=MAX_PACKAGES+1)
    return out


def retain_index_row(row,key,stock,metadata,sources):
    """Keep authenticated identity and archive hashes even when optional
    Installed-Size is absent. Such rows are not install-eligible unless an
    exact matching signed index supplies the known size.
    """
    ident=identity(row);sha=row["SHA256"];size=row["Size"];installed=row.get("Installed-Size")
    require(SHA.fullmatch(sha) and size.isdigit() and (installed is None or installed.isdigit()))
    value=(sha,int(size),None if installed is None else int(installed))
    if ident in stock:
        previous=stock[ident]
        require(previous[:2]==value[:2] and (previous[2] is None or value[2] is None or previous[2]==value[2]))
        if previous[2] is not None or value[2] is None:return
    # Keep the exact matching index that actually supplies Installed-Size;
    # guest independently rechecks selected archive hash/size/installed size.
    stock[ident]=value;metadata[ident]=row;sources[ident]=key


def exact_eligible_plan(plan,candidate,stock):
    # No download for an addition with unknown signed installed-size. Never
    # infer zero, estimate from compressed bytes, or skip a selected package.
    for ident in plan.values():
        if ident==candidate:continue
        require(ident in stock and type(stock[ident][2]) is int and stock[ident][2]>=0)


def package_indexes(lists,bundle,temporary,env,now):
    """Validate actual APT cached uncompressed bytes against signed releases."""
    indexes=[];stock={};metadata={};sources={}
    for suite,url in sorted(URLS.items()):
        server=url.removeprefix("https://").replace("/","_")
        prefix=server+"_dists_"+suite
        signed=lists/(prefix+"_InRelease")
        require(signed.is_file() and not signed.is_symlink())
        for component in sorted(COMPONENTS):
            key=suite+"-"+component
            candidates=[lists/(prefix+"_"+component+"_binary-amd64_Packages"+suffix) for suffix in ARCH_SUFFIXES]
            existing=[p for p in candidates if p.is_file() and not p.is_symlink()];require(len(existing)==1)
            index=bundle/(key+".packages");release=bundle/(key+".inrelease")
            shutil.copyfile(signed,release)
            bounded_output(["/usr/lib/apt/apt-helper","cat-file",str(existing[0])],index,env,MAX_INDEX,25)
            raw=authenticated_index(release,index,suite,component,now,temporary)
            for row in deb822(raw):
                retain_index_row(row,key,stock,metadata,sources)
            indexes.append({"suite":suite,"component":component})
    return indexes,stock,metadata,sources


def create_gui_bundle(root,checkout,signed_manifest,expected_base_sha,expected_package_sha,expected_engine_sha,expected_image_sha):
    if __package__:from . import gui_orchestration as o
    else:import gui_orchestration as o
    stage='bundle_admission'
    try:
        # Future explicit draft caller only. Nothing acquires until all these
        # existing hosted and exact same-job candidate guards have passed.
        try:
            from host import guard, git, IMAGE_NAME
        except ModuleNotFoundError:
            from scripts.b1_guest_suspend.host import guard, git, IMAGE_NAME
        guard()
        require(os.environ.get("PB_B1_GUI_OFFLINE_PROVISION_REVIEWED")=="1")
        runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        require(root.resolve()==root and root.parent==runner and root.stat().st_uid==os.geteuid() and stat.S_IMODE(root.stat().st_mode)==0o700)
        require(checkout.resolve()==checkout and git("rev-parse","HEAD").decode().strip()==os.environ["GITHUB_SHA"])
        stage="bundle_package_inventory"
        base_sha,size=digest(signed_manifest,1024**2);require(base_sha==expected_base_sha)
        baseline=baseline_manifest(signed_manifest.read_bytes())
        packages=list((checkout/"desktop/src-tauri/target").glob("**/bundle/deb/*.deb"))
        require(len(packages)==1);package=packages[0]
        candidate_sha,candidate_size=digest(package,MAX_PACKAGE)
        require(candidate_sha==expected_package_sha and digest(runner/"prb013-install/candidate.deb",MAX_PACKAGE)==(candidate_sha,candidate_size))
        require(digest(checkout/"desktop/src-tauri/generated/productbrain-engine",MAX_PACKAGE)[0]==expected_engine_sha)
        bundle=root/"gui-transfer";bundle.mkdir(mode=0o700)
        temporary=root/"gui-acquire";temporary.mkdir(mode=0o700)
        env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(temporary),"TMPDIR":str(temporary)}
        stage="bundle_package_archive"
        key,installed=package_metadata(package,env);require(key==("product-brain","0.0.3","amd64"))
        (engine_sha,engine_size),(binary_sha,binary_size)=archive_identity(package,temporary,env)
        require(engine_sha==expected_engine_sha)
        candidate={"file":"candidate.deb","name":key[0],"version":key[1],"arch":key[2],"sha256":candidate_sha,
                   "size":candidate_size,"installed_kib":installed,"engine_sha256":engine_sha,"engine_size":engine_size,
                   "binary_sha256":binary_sha,"binary_size":binary_size}
        shutil.copyfile(package,bundle/"candidate.deb");shutil.copyfile(signed_manifest,bundle/"base.manifest")
        lists=temporary/"lists";lists.mkdir();(lists/"partial").mkdir()
        archives=temporary/"archives";archives.mkdir();(archives/"partial").mkdir()
        stage="bundle_image_status"
        if __package__:from . import signed_image_status
        else:import signed_image_status
        status_raw,status_sha=signed_image_status.extract(root/IMAGE_NAME,signed_manifest,expected_image_sha,base_sha,temporary)
        require(hashlib.sha256(status_raw).hexdigest()==status_sha)
        raw_status_identities(status_raw,baseline)
        status=temporary/"status";status.write_bytes(status_raw);status.chmod(0o600)
        sources=temporary/"sources";sources.mkdir()
        stage="bundle_archive_keyring_pinned"
        with stock_keyring_snapshot(temporary,"archive") as keyring:
            stage="bundle_apt_config"
            source=temporary/"ubuntu.list"
            source.write_text("".join(f"deb [arch=amd64 signed-by={keyring}] {url} {suite} main universe\n" for suite,url in sorted(URLS.items())))
            config,values=private_apt_config(temporary,source,lists,status,archives);env["APT_CONFIG"]=str(config)
            validate_apt_dump(command(["/usr/bin/apt-config","dump"],env),values)
            common=["/usr/bin/apt-get","-o","Dir::Cache::pkgcache=",
                    "-o","Dir::Cache::srcpkgcache=","-o","Debug::NoLocking=true","-o","APT::Architecture=amd64",
                    "-o","Acquire::Languages=none","-o","Acquire::Retries=0","-o","Acquire::AllowInsecureRepositories=false",
                    "-o","APT::Get::AllowUnauthenticated=false"]
            stage="bundle_apt_update"
            command([*common,"-o","APT::Update::Error-Mode=any","update"],env,timeout=100)
            stage="bundle_indexes"
            indexes,stock,metadata,locations=package_indexes(lists,bundle,temporary,env,datetime.now(timezone.utc))
            stage="bundle_solver"
            require(digest(status,MAX_STATUS)[0]==status_sha)
            install=["--no-install-recommends","--no-remove","install",str(bundle/"candidate.deb"),*sorted(REQUIRED_TOOLS)]
            plan=fresh_solver_plan(command([*common,"-s",*install],env,timeout=30),baseline,metadata,key)
            exact_eligible_plan(plan,key,stock)
            stage="bundle_download"
            command([*common,"--download-only","-y",*install],env,timeout=120)
        found={}
        for downloaded in sorted(archives.glob("*.deb")):
            ident,installed_kib=package_metadata(downloaded,env)
            require(ident!=key and ident[0] in plan and plan[ident[0]]==ident and ident[0] not in found)
            sha,size=digest(downloaded,MAX_PACKAGE);require(stock[ident]==(sha,size,installed_kib))
            file=sha+".deb";require(not (bundle/file).exists())
            shutil.copyfile(downloaded,bundle/file)
            found[ident[0]]={"name":ident[0],"version":ident[1],"arch":ident[2],"sha256":sha,"size":size,
                            "installed_kib":installed_kib,"index":locations[ident],"file":file}
        require(set(found)==set(plan)-{key[0]})
        records=[found[n] for n in sorted(found)]
        require(candidate["installed_kib"]+sum(x["installed_kib"] for x in records)<=MAX_INSTALLED_KIB)
        stage="bundle_iso"
        raw=json.dumps({"candidate":candidate,"stock":records,"indexes":indexes,"base_sha256":base_sha,"image_sha256":expected_image_sha,"status_sha256":status_sha},sort_keys=True,separators=(",",":")).encode("ascii")
        require(len(raw)<=65536)
        (bundle/"bundle.json").write_bytes(raw)
        require(sum(p.stat().st_size for p in bundle.iterdir())<=MAX_BUNDLE)
        iso=root/"gui.iso"
        command(["/usr/bin/genisoimage","-quiet","-r","-V","PBGUI","-o",str(iso),str(bundle)],env,timeout=35)
        digest(iso,MAX_BUNDLE+8*1024**2)
        require(sorted(command(["/usr/bin/isoinfo","-R","-f","-i",str(iso)],env,timeout=10).splitlines())==sorted(("/"+p.name).encode() for p in bundle.iterdir()))
        require(command(["/usr/bin/isoinfo","-R","-i",str(iso),"-x","/bundle.json"],env,timeout=10)==raw)
        iso.chmod(0o400)
        return iso,hashlib.sha256(raw).hexdigest()
    except o.StageHeld:raise
    except Exception:raise o.StageHeld(stage) from None
