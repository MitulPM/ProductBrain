"""Stage 2 exact re-acquisition of the independently reviewed public wheel manifest."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

# Python -I excludes the script directory; explicitly use this exact checked-out
# reviewed helper, never environment-selected code or acquired wheel modules.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from acquire_dbos_comparison_wheels import (
    MAX_JSON, PINS, Rejected, active_dependencies, fetch, select_wheel, wheel_metadata,
)

REVIEWED = Path(__file__).with_name("dbos_comparison_wheels.reviewed.json")
MANIFEST_SHA = "9121386453c61c67fbbe0783f08f242b192b32eb7c179af7739ad77a06db73b0"
TOTAL_BYTES = 10062929


def reviewed(path=REVIEWED):
    rows=json.loads(path.read_text(encoding="utf-8"))
    canonical=json.dumps(rows,sort_keys=True,separators=(",",":")).encode("ascii")
    if sha256(canonical).hexdigest()!=MANIFEST_SHA or not isinstance(rows,list) or len(rows)!=11:
        raise Rejected("reviewed_manifest_mismatch")
    if [row["name"] for row in rows]!=sorted(PINS):
        raise Rejected("reviewed_manifest_names")
    for row in rows:
        if (set(row)!={"name","version","filename","bytes","sha256"}
                or row["version"]!=PINS[row["name"]]
                or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",row["filename"])
                or not re.fullmatch(r"[0-9a-f]{64}",row["sha256"])
                or type(row["bytes"]) is not int or not 0<row["bytes"]<=16*1024*1024):
            raise Rejected("reviewed_manifest_entry")
    if len({row["filename"] for row in rows})!=11 or sum(row["bytes"] for row in rows)!=TOTAL_BYTES:
        raise Rejected("reviewed_manifest_inventory")
    return rows


def lock_text(rows):
    return "".join(f'{row["name"]}=={row["version"]} --hash=sha256:{row["sha256"]}\n' for row in rows)


def exact_public_entry(release, row, tags):
    # Do not re-resolve, upgrade, select a new wheel, or accept another hash.
    exact=[item for item in release["urls"] if item.get("filename")==row["filename"]]
    if len(exact)!=1:
        raise Rejected("reviewed_wheel_missing")
    found,url=select_wheel({"info":release["info"],"urls":exact},row["name"],row["version"],tags)
    if found!=row:
        raise Rejected("reviewed_wheel_changed")
    return url


def verify_closure(metadata):
    from pip._vendor.packaging.markers import default_environment
    env=default_environment()
    requested={"dbos":set()}
    processed={}
    while True:
        pending=sorted(name for name,extras in requested.items() if processed.get(name)!=extras)
        if not pending:
            break
        name=pending[0]
        if name not in metadata:
            raise Rejected("reviewed_closure_missing")
        extras=set(requested[name])
        declared,provided=metadata[name]
        for dep,dep_extras in active_dependencies(declared,extras,provided,PINS,env).items():
            requested.setdefault(dep,set()).update(dep_extras)
        processed[name]=extras
    if set(requested)!=set(metadata):
        raise Rejected("reviewed_closure_changed")


def verify_files(work, rows):
    wheelhouse=work/"wheelhouse"
    if not wheelhouse.is_dir() or wheelhouse.is_symlink() or sorted(p.name for p in wheelhouse.iterdir())!=sorted(row["filename"] for row in rows):
        raise Rejected("reviewed_wheelhouse_inventory")
    metadata={}
    for row in rows:
        path=wheelhouse/row["filename"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=row["bytes"]:
            raise Rejected("reviewed_file_changed")
        metadata[row["name"]]=wheel_metadata(path.read_bytes(),row)
    verify_closure(metadata)
    lock=work/"reviewed-lock.txt"
    if lock.is_symlink() or not lock.is_file() or lock.read_text(encoding="ascii")!=lock_text(rows):
        raise Rejected("reviewed_install_lock_changed")


def acquire_exact(work, rows, fetch_public=fetch):
    from pip._vendor.packaging.tags import sys_tags
    import platform
    if sys.platform!="linux" or platform.machine()!="x86_64" or sys.version_info[:2]!=(3,12) or platform.python_implementation()!="CPython":
        raise Rejected("unexpected_runner_platform")
    deadline=time.monotonic()+130
    wheelhouse=work/"wheelhouse"
    wheelhouse.mkdir(mode=0o700)
    tags=list(sys_tags())
    for row in rows:
        release=json.loads(fetch_public("https://pypi.org/pypi/"+row["name"]+"/"+row["version"]+"/json","pypi.org",MAX_JSON,deadline))
        url=exact_public_entry(release,row,tags)
        payload=fetch_public(url,"files.pythonhosted.org",row["bytes"],deadline)
        wheel_metadata(payload,row)
        with (wheelhouse/row["filename"]).open("xb") as file:
            file.write(payload)
    with (work/"reviewed-lock.txt").open("x",encoding="ascii") as file:
        file.write(lock_text(rows))
    verify_files(work,rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work",type=Path)
    parser.add_argument("--verify",action="store_true",help="offline local bytes/metadata verification only")
    args=parser.parse_args()
    start=time.monotonic()
    try:
        rows=reviewed()
        work=args.work.resolve(strict=True)
        if not work.is_dir() or (work.stat().st_mode&0o077)!=0 or args.work.is_symlink():
            raise Rejected("untrusted_disposable_directory")
        if args.verify:
            verify_files(work,rows)
        else:
            acquire_exact(work,rows)
        print(json.dumps({"stage":"prb011-reviewed-wheel-lock","status":"verified_local" if args.verify else "reacquired_exact_reviewed_wheels",
                          "manifest_sha256":MANIFEST_SHA,"wheel_count":len(rows),"total_wheel_bytes":TOTAL_BYTES,
                          "elapsed_ms":round((time.monotonic()-start)*1000)},sort_keys=True))
    except Exception as error:
        reason=str(error) if isinstance(error,Rejected) else "reviewed_acquisition_or_metadata_error"
        print(json.dumps({"stage":"prb011-reviewed-wheel-lock","status":"held","reason":reason,
                          "elapsed_ms":round((time.monotonic()-start)*1000)},sort_keys=True))
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
