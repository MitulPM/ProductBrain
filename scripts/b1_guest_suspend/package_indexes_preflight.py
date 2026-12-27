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
from tempfile import TemporaryDirectory

from .host import guard
from .gui_offline_transport import (
    URLS, COMPONENTS, package_indexes, stock_keyring_snapshot,
    private_apt_config, validate_apt_dump, command, require,
)

PHASES=("admission", "archive_keyring_pinned", "apt_config", "apt_update", "package_indexes")


def preflight():
    stage="admission"
    try:
        guard()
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
        return {"stage":stage,"state":"passed","qualifies_product":False}
    except Exception:
        # No stderr, path, package name, raw data, dynamic exception or
        # externally supplied value reaches the hosted log.
        return {"stage":stage,"state":"held","qualifies_product":False}


def main():
    result=preflight()
    print(json.dumps(result,sort_keys=True,separators=(",",":")),flush=True)
    return 0 if result["state"]=="passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
