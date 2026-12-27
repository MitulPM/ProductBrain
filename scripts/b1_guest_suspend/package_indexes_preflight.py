"""Optional hosted signed APT index preflight, no app build, install or VM.

Reuse the exact GUI diagnostic's independent signed index verifier. The APT
bootstrap intentionally mirrors its closed sources/config/command contract;
no caller paths or URLs, no product package, no output of raw APT metadata.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import sys
import hashlib
from tempfile import TemporaryDirectory

from .host import guard, authenticate_image, IMAGE_NAME, IMAGE_MANIFEST
from . import signed_image_status
from .gui_offline_transport import (
    URLS, COMPONENTS, package_indexes, stock_keyring_snapshot,
    private_apt_config, validate_apt_dump, command, require, digest, baseline_manifest,
    fresh_solver_plan, exact_eligible_plan, REQUIRED_TOOLS, MAX_STATUS,
)

PHASES=("admission", "archive_keyring_pinned", "apt_config", "apt_update", "package_indexes",
        "stock_image_authentication","stock_image_status","stock_solver_check","stock_solver_plan",
        "stock_solver_selected_size","stock_solver", *signed_image_status.STAGES)


def preflight(*,stock_only=False):
    stage="admission"
    try:
        guard();require(type(stock_only)is bool)
        runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        require(runner.is_dir() and runner.stat().st_uid==os.geteuid())
        with TemporaryDirectory(prefix="pb-index-preflight-",dir=runner) as folder:
            root=Path(folder).resolve(strict=True)
            require(root.parent==runner and stat.S_IMODE(root.stat().st_mode)==0o700)
            bundle=root/"gui-transfer";bundle.mkdir(mode=0o700)
            temporary=root/"gui-acquire";temporary.mkdir(mode=0o700)
            env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(temporary),"TMPDIR":str(temporary)}
            lists=temporary/"lists";lists.mkdir();(lists/"partial").mkdir()
            archives=temporary/"archives";archives.mkdir();(archives/"partial").mkdir()
            status=temporary/"status";status.touch()
            if stock_only:
                # Separate optional diagnostic, never an app package solve.
                stage="stock_image_authentication"
                image_sha,_=authenticate_image(root)
                manifest=root/IMAGE_MANIFEST;base_sha=digest(manifest,1024**2)[0]
                baseline=baseline_manifest(manifest.read_bytes())
                stage="stock_image_status"
                def phase(value):
                    nonlocal stage
                    require(value in signed_image_status.STAGES);stage=value
                raw,status_sha=signed_image_status.extract(root/IMAGE_NAME,manifest,image_sha,base_sha,temporary,phase=phase)
                require(hashlib.sha256(raw).hexdigest()==status_sha)
                signed_image_status.raw_status_identities(raw,baseline)
                status.write_bytes(raw);status.chmod(0o600)
            (temporary/"sources").mkdir()
            stage="archive_keyring_pinned"
            with stock_keyring_snapshot(temporary,"archive") as keyring:
                stage="apt_config"
                source=temporary/"ubuntu.list"
                source.write_text("".join(f"deb [arch=amd64 signed-by={keyring}] {url} {suite} main universe\n" for suite,url in sorted(URLS.items())))
                config,values=private_apt_config(temporary,source,lists,status,archives)
                env["APT_CONFIG"]=str(config)
                validate_apt_dump(command(["/usr/bin/apt-config","dump"],env),values)
                common=["/usr/bin/apt-get","-o","Dir::Cache::pkgcache=",
                        "-o","Dir::Cache::srcpkgcache=","-o","Debug::NoLocking=true","-o","APT::Architecture=amd64",
                        "-o","Acquire::Languages=none","-o","Acquire::Retries=0","-o","Acquire::AllowInsecureRepositories=false",
                        "-o","APT::Get::AllowUnauthenticated=false"]
                stage="apt_update"
                command([*common,"-o","APT::Update::Error-Mode=any","update"],env,timeout=100)
                stage="package_indexes"
                indexes,stock,metadata,locations=package_indexes(lists,bundle,temporary,env,datetime.now(timezone.utc))
                expected={(suite,component) for suite in URLS for component in COMPONENTS}
                require(len(indexes)==len(expected) and {(item["suite"],item["component"]) for item in indexes}==expected)
                require(bool(stock) and bool(metadata) and bool(locations))
                if stock_only:
                    stage="stock_solver_check"
                    require(digest(status,MAX_STATUS)[0]==status_sha)
                    command([*common,"-s","check"],env,timeout=30)
                    stage="stock_solver_plan"
                    raw=command([*common,"-s","--no-install-recommends","--no-remove","install",*sorted(REQUIRED_TOOLS)],env,timeout=30)
                    plan=fresh_solver_plan(raw,baseline,metadata,None)
                    stage="stock_solver_selected_size"
                    exact_eligible_plan(plan,None,stock)
                    require(digest(status,MAX_STATUS)[0]==status_sha)
                    stage="stock_solver"
        return {"stage":stage,"state":"passed","qualifies_product":False}
    except Exception:
        # No stderr, path, package name, raw data, dynamic exception or
        # externally supplied value reaches the hosted log.
        return {"stage":stage,"state":"held","qualifies_product":False}


def main():
    require(sys.argv[1:] in ([],["--stock-only"]))
    result=preflight(stock_only=sys.argv[1:]==["--stock-only"])
    print(json.dumps(result,sort_keys=True,separators=(",",":")),flush=True)
    return 0 if result["state"]=="passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
