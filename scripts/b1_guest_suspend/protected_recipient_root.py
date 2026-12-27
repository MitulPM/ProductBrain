"""Disabled exact same-job pinned public binary and private guest-root preparation.

No new acquisition, service/account creation, host mount, real agent or model.
A later reviewed guest controller must supply exact independently observed
startup receipt and protected broker socket. Preparation alone is not proof.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

if __package__:
    from . import protected_recipient_service as service
else:
    import protected_recipient_service as service

REVIEWED_ROOT_PROVISION=False
PREFIX="productbrain-codex-host"
PACKAGE="0.172.0"
PLATFORM_VERSION=PACKAGE+"-linux-x64"
PLATFORM="node_modules/@openai/codex-linux-x64"
# Authenticated official public registry metadata for exact wrapper0.172.0
# declares the linux-x64 optional dependency as an npm alias, not a distinct
# package publication. Never accept an unrelated platform tarball.
WRAPPER_INTEGRITY="sha512-yHf/6wbw4Zvha2M2ylDhDrU9FgfKLYgV6xSzSjlz3gxQNsiVLkXo+fPGwBqvP0A5geLtZs9wAbq+1v7+ZVWJ0g=="
PLATFORM_INTEGRITY="sha512-YJq6Wz3PFXV5LZ0OQc3/o+gpM3pLmQ/8n8uM2zF/m0O/8zED+uSPT8Ln1KGRrqR8Q6eon9YdWlhueAunVTZ+eg=="
BINARY=PLATFORM+"/vendor/x86_64-unknown-linux-musl/bin/codex"
MEDIA=Path("/run/pb-protected-recipient-media")
PAYLOAD={
    "protected_recipient_service.py":"scripts/b1_guest_suspend/protected_recipient_service.py",
    "mcp_helper.py":"scripts/b1_guest_suspend/protected_recipient_mcp_helper.py",
    "preflight.py":"scripts/b1_guest_suspend/protected_recipient_preflight.py",
    "mcp_stdio.py":"engine/python/mcp_stdio.py",
    "operations.py":"engine/python/operations.py",
    "protected_mcp_wire.py":"engine/python/protected_mcp_wire.py",
}
FILES=frozenset(PAYLOAD)|{"codex"}
MAX_MANIFEST=8192
MAX_SOURCE=65536
RECEIPT_FIELDS={"candidate","tree","binary_sha256","run","attempt","state","qualifies_recipient","qualifies_product"}
MANIFEST_FIELDS={"candidate","tree","run","attempt","version","files","config_sha256","startup_sha256"}
HEX=re.compile(r"[a-f0-9]{40}\Z")
SHA=re.compile(r"[a-f0-9]{64}\Z")
NUM=re.compile(r"[1-9][0-9]{0,19}\Z")


def require(ok):service.require(ok)
def digest(raw):return hashlib.sha256(raw).hexdigest()
def canonical(row):return json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def decode(raw,limit):
    require(type(raw) is bytes and 0<len(raw)<=limit)
    try:return json.loads(raw,object_pairs_hook=service.unique)
    except (ValueError,UnicodeError,RecursionError):raise service.Held("Recipient manifest held.") from None


def identity_fields(row):
    require(all(type(row[k]) is str and HEX.fullmatch(row[k]) for k in ("candidate","tree")))
    require(all(type(row[k]) is str and NUM.fullmatch(row[k]) for k in ("run","attempt")))


def startup_record(raw,expected):
    """Exact fixed projection of future authenticated same-job startup step.

    A caller must derive this from actual bounded startup and exact pinned
    artifact; a self-asserted environment flag is not proof. Current mode
    remains hard disabled independently of this record.
    """
    require(type(expected) is str and SHA.fullmatch(expected) and digest(raw)==expected)
    row=decode(raw,2048)
    require(type(row) is dict and set(row)==RECEIPT_FIELDS and canonical(row)==raw)
    identity_fields(row)
    require(type(row["binary_sha256"]) is str and SHA.fullmatch(row["binary_sha256"])
            and row["state"]=="startup-observed" and row["qualifies_recipient"] is False
            and row["qualifies_product"] is False)
    return row


def lock_identity(raw,*,stage_observer=lambda _:None):
    stage_observer("lock_shape")
    row=decode(raw,1024*1024)
    try:
        packages=row["packages"];wrapper=packages["node_modules/@openai/codex"];platform=packages[PLATFORM]
        stage_observer("lock_wrapper")
        require(row["lockfileVersion"]==3 and wrapper["version"]==PACKAGE)
        stage_observer("lock_wrapper_resolved")
        require(wrapper["resolved"]=="https://registry.npmjs.org/@openai/codex/-/codex-"+PACKAGE+".tgz")
        stage_observer("lock_wrapper_integrity")
        require(wrapper["integrity"]==WRAPPER_INTEGRITY)
        stage_observer("lock_wrapper_alias")
        require(wrapper["optionalDependencies"]["@openai/codex-linux-x64"]=="npm:@openai/codex@"+PLATFORM_VERSION)
        # Exact same stock alias checks; stage labels reveal no metadata.
        stage_observer("lock_platform")
        require(platform["name"]=="@openai/codex" and platform["version"]==PLATFORM_VERSION)
        stage_observer("lock_platform_resolved")
        require(platform["resolved"]=="https://registry.npmjs.org/@openai/codex/-/codex-"+PLATFORM_VERSION+".tgz")
        stage_observer("lock_platform_integrity")
        require(platform["integrity"]==PLATFORM_INTEGRITY and type(platform["integrity"]) is str and re.fullmatch(r"sha512-[A-Za-z0-9+/]+={0,2}",platform["integrity"])
                and len(base64.b64decode(platform["integrity"][7:],validate=True))==64)
    except (KeyError,TypeError,ValueError):raise service.Held("Pinned package identity held.") from None
    return True


def file_row(raw,maximum):
    require(type(raw) is bytes and 0<len(raw)<=maximum)
    return {"sha256":digest(raw),"size":len(raw)}


def manifest(raw,expected):
    require(type(expected) is str and SHA.fullmatch(expected) and digest(raw)==expected)
    row=decode(raw,MAX_MANIFEST)
    require(type(row) is dict and set(row)==MANIFEST_FIELDS and canonical(row)==raw)
    identity_fields(row)
    require(row["version"]==PACKAGE and row["config_sha256"]==digest(service.config_bytes())
            and type(row["startup_sha256"]) is str and SHA.fullmatch(row["startup_sha256"]))
    require(type(row["files"]) is dict and set(row["files"])==FILES)
    for name,item in row["files"].items():
        require(type(item) is dict and set(item)=={"sha256","size"}
                and type(item["sha256"]) is str and SHA.fullmatch(item["sha256"])
                and type(item["size"]) is int and 0<item["size"]<=(service.MAX_BINARY if name=="codex" else MAX_SOURCE))
    return row


def read_exact(path,maximum,uid,*,stage_observer=lambda _:None,size_observer=lambda _:None):
    path=Path(path)
    stage_observer("file_identity")
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode)
            and info.st_uid==uid and info.st_mode&0o022==0)
    stage_observer("file_links")
    require(info.st_nlink==1)
    stage_observer("file_size")
    size_observer(info.st_size)
    require(0<info.st_size<=maximum)
    stage_observer("file_descriptor")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        opened=os.fstat(stream.fileno());raw=stream.read(maximum+1);after=os.fstat(stream.fileno())
    stage_observer("file_stability")
    sig=lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    require(sig(info)==sig(opened)==sig(after)==sig(path.lstat()) and len(raw)==info.st_size)
    return raw


def elf(raw):
    require(len(raw)>=64 and raw[:6]==b"\x7fELF\x02\x01" and int.from_bytes(raw[18:20],"little")==62)
    return raw


def pinned_binary(raw,expected):
    """Actual public pinned ELF only. Synthetic shape helpers do not admit it."""
    require(expected==service.PINNED_BINARY_SHA256 and len(raw)==service.PINNED_BINARY_SIZE)
    require(elf(raw)==raw and digest(raw)==expected)
    return raw


def payload_record(startup,files):
    require(set(files)==FILES)
    row={k:startup[k] for k in ("candidate","tree","run","attempt")}
    row.update(version=PACKAGE,files={name:file_row(raw,service.MAX_BINARY if name=="codex" else MAX_SOURCE)
                                       for name,raw in files.items()},config_sha256=digest(service.config_bytes()),
               startup_sha256=digest(canonical(startup)))
    require(row["files"]["codex"]["sha256"]==startup["binary_sha256"])
    return row


def create_transport(root,startup_raw,startup_sha):
    # Exact existing pinned public artifact only; no npm invocation or
    # dependency acquisition. Hard refusal before any host/file action.
    require(REVIEWED_ROOT_PROVISION is True)
    return _create_media(root,startup_raw,startup_sha,include_lock=True)


def create_read_only_probe_media(root,startup_raw,startup_sha):
    """Separate optional source-guest readback only; never admit root or host."""
    require(os.environ.get("PB_B1_STARTUP_MEDIA_PROBE")=="1")
    return _create_media(root,startup_raw,startup_sha,include_lock=True)


def _create_media(root,startup_raw,startup_sha,include_lock=False):
    if __package__:
        from . import host
    else:
        import host
    host.guard()
    startup=startup_record(startup_raw,startup_sha)
    candidate=os.environ["GITHUB_SHA"]
    tree=host.git("rev-parse","HEAD^{tree}").decode().strip()
    require((startup["candidate"],startup["tree"],startup["run"],startup["attempt"])
            ==(candidate,tree,os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_RUN_ATTEMPT"]))
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(root)
    require(root.parent==runner and root.resolve(strict=True)==root and root.stat().st_uid==os.geteuid()
            and stat.S_IMODE(root.stat().st_mode)==0o700)
    prefix=runner/PREFIX
    path=prefix/BINARY
    require(os.environ.get("PB_CODEX_FIXTURE_EXE")==str(path))
    lock=read_exact(prefix/"package-lock.json",1024*1024,os.geteuid())
    lock_identity(lock)
    files={"codex":pinned_binary(read_exact(path,service.MAX_BINARY,os.geteuid()),startup["binary_sha256"])}
    for name,source in PAYLOAD.items():
        files[name]=host.git("show",candidate+":"+source)
    row=payload_record(startup,files);raw=canonical(row);expected=digest(raw)
    require(manifest(raw,expected)==row)
    stage=root/"recipient-transfer";stage.mkdir(mode=0o700)
    payload={**files,"manifest.json":raw,"startup.json":startup_raw}
    if include_lock:payload["package-lock.json"]=lock
    for name,value in payload.items():
        with (stage/name).open("xb") as stream:stream.write(value)
        (stage/name).chmod(0o400)
    iso=root/"recipient.iso"
    subprocess.run(["genisoimage","-quiet","-r","-V","PBRECIPIENT","-o",str(iso),str(stage)],check=True,timeout=30)
    meta=iso.lstat()
    require(iso.resolve(strict=True)==iso and stat.S_ISREG(meta.st_mode) and meta.st_nlink==1
            and meta.st_uid==os.geteuid() and 0<meta.st_size<=service.MAX_BINARY+2*1024**2)
    def read_iso(*args):
        return subprocess.run(["isoinfo","-R","-i",str(iso),*args],capture_output=True,check=True,timeout=30).stdout
    require(sorted(read_iso("-f").splitlines())==sorted(("/"+name).encode() for name in payload))
    for name,value in payload.items():
        require(read_iso("-x","/"+name)==value)
    iso.chmod(0o400)
    return (row,expected,iso,digest(lock)) if include_lock else (row,expected,iso)


def root_directory(path):
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISDIR(info.st_mode)
            and info.st_uid==info.st_gid==0 and info.st_mode&0o022==0)


def mounted_media():
    # Existing guest controller owns mounting/unmounting, never arbitrary
    # block paths. Independently bind this exact read-only labeled medium.
    device=Path("/dev/disk/by-label/PBRECIPIENT").resolve(strict=True)
    require(re.fullmatch(r"/dev/vd[b-z]",str(device)) and stat.S_ISBLK(device.stat().st_mode))
    out=subprocess.run(["/usr/sbin/blockdev","--getro",str(device)],capture_output=True,check=True,timeout=5,
                       env={"PATH":"/usr/bin:/bin","LANG":"C"}).stdout
    require(out.strip()==b"1")
    rows=[line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()]
    matches=[row for row in rows if len(row)>9 and row[4]==str(MEDIA)]
    require(len(matches)==1)
    row=matches[0];sep=row.index("-")
    require({"ro","nodev","nosuid","noexec"}<=set(row[5].split(",")) and row[sep+1]=="iso9660" and row[sep+2]==str(device))
    root_directory(MEDIA)


def create_directory(path,uid=0,mode=0o555):
    path.mkdir(mode=0o700)
    os.chown(path,uid,uid)
    path.chmod(mode)
    info=path.lstat()
    require(path.resolve(strict=True)==path and stat.S_ISDIR(info.st_mode)
            and info.st_uid==info.st_gid==uid and stat.S_IMODE(info.st_mode)==mode)


def create_file(path,raw,mode):
    with path.open("xb") as stream:stream.write(raw)
    os.chown(path,0,0);path.chmod(mode)
    # Empty mount placeholders are intentionally not executable/readable data.
    if raw:service.exact_file(path,digest(raw),len(raw),max(len(raw),1),mode=mode)


def prepare_root(expected,candidate,tree,session_id,controller_pid,*,owner_binding_raw=None,owner_binding_sha=None,lock_sha=None):
    """Future signed no-NIC guest only, never launch or configure a service.

    Base must be absent, no reuse/overwrite. On any partial failure the
    dedicated outer guest is held/disposed, never run from partial state.
    """
    require(REVIEWED_ROOT_PROVISION is True)
    service.stock_guest_guard()
    require(Path(__file__).resolve()==Path("/run/pb-suspend-preview/protected_recipient_root.py"))
    require(type(controller_pid) is int and controller_pid==os.getpid() and controller_pid>1
            and type(session_id) is str and re.fullmatch(r"[a-f0-9]{32}",session_id))
    # Future trusted owner controller supplies exact canonical binding bytes
    # from prepare_mcp_boundary, independent of all MCP tool input. A parsed
    # binding never qualifies the recipient or enables this guarded path.
    from engine.python.protected_mcp_wire import parse_binding
    require(parse_binding(owner_binding_raw,owner_binding_sha,session_id).session_id==session_id)
    for path in (Path("/"),Path("/run"),Path("/opt"),service.BROKER.parent):root_directory(path)
    sock=service.BROKER.lstat()
    require(service.BROKER.resolve(strict=True)==service.BROKER and stat.S_ISSOCK(sock.st_mode)
            and sock.st_uid==0 and sock.st_gid==service.UID and stat.S_IMODE(sock.st_mode)==0o660)
    mounted_media()
    require({path.name for path in MEDIA.iterdir()}==FILES|{"manifest.json","startup.json","package-lock.json"})
    lock=read_exact(MEDIA/"package-lock.json",1024*1024,0)
    require(type(lock_sha) is str and SHA.fullmatch(lock_sha) and digest(lock)==lock_sha and lock_identity(lock))
    raw=read_exact(MEDIA/"manifest.json",MAX_MANIFEST,0);row=manifest(raw,expected)
    require((row["candidate"],row["tree"])==(candidate,tree))
    startup=startup_record(read_exact(MEDIA/"startup.json",2048,0),row["startup_sha256"])
    require((startup["candidate"],startup["tree"],startup["run"],startup["attempt"])
            ==(candidate,tree,row["run"],row["attempt"]))
    files={name:read_exact(MEDIA/name,service.MAX_BINARY if name=="codex" else MAX_SOURCE,0) for name in FILES}
    require(payload_record(startup,files)==row and pinned_binary(files["codex"],startup["binary_sha256"])==files["codex"])
    require(not os.path.lexists(service.BASE))
    # Root-owned parents prevent profile directory replacement after the
    # immutable config file is mounted. Only selected scratch dirs writable.
    create_directory(service.BASE,mode=0o755)
    create_directory(service.ROOT,mode=0o755)
    for name in ("usr","opt","run","data","dev","proc","sys","tmp","var"):
        create_directory(service.ROOT/name,mode=0o755)
    for name in ("bin","sbin","lib","lib64"):
        (service.ROOT/name).symlink_to("usr/"+name)
    create_directory(service.ROOT/"var/tmp",mode=0o755)
    create_directory(service.ROOT/"run/productbrain-context",mode=0o755)
    create_file(service.ROOT/"run/productbrain-context/broker.sock",b"",0o444)
    create_directory(service.ROOT/"opt/productbrain",mode=0o755)
    create_directory(service.DATA)
    # Temporarily allow root's creation; each child is owned by fixed UID,
    # root-owned parent never grants rename/delete across scopes.
    for name in ("profile","project","tmp","run"):
        create_directory(service.DATA/name,service.UID,0o700)
    create_file(service.DATA/"profile/config.toml",b"",0o444)
    create_file(service.CONFIG_SOURCE,service.config_bytes(),0o444)
    for name,value in files.items():create_file(service.ROOT/"opt/productbrain"/name,value,0o555 if name=="codex" else 0o444)
    admission={"candidate":candidate,"tree":tree,"binary_sha256":row["files"]["codex"]["sha256"],
        "binary_size":row["files"]["codex"]["size"],"helper_sha256":row["files"]["mcp_helper.py"]["sha256"],
        "helper_size":row["files"]["mcp_helper.py"]["size"],"config_sha256":row["config_sha256"],
        "controller_pid":controller_pid,"session_id":session_id,"binding_sha256":owner_binding_sha,
        "wire_sha256":row["files"]["protected_mcp_wire.py"]["sha256"],"wire_size":row["files"]["protected_mcp_wire.py"]["size"]}
    data=canonical(admission);require(service.admission(data)==admission)
    create_file(service.ROOT/"opt/productbrain/product-binding.json",owner_binding_raw,0o444)
    create_file(service.ROOT/"opt/productbrain/admission.json",data,0o444)
    # Only after all preparation: exact objects for future isolation proof.
    info=lambda p:p.lstat()
    pin=lambda p:(info(p).st_dev,info(p).st_ino,stat.S_IFMT(info(p).st_mode))
    require((sock.st_dev,sock.st_ino)==pin(service.BROKER)[:2])
    return {"state":"synthetic_root_prepared","qualifies_recipient":False,"qualifies_product":False,
            "manifest_sha256":expected,"cleanup_pins":{"base":pin(service.BASE),"broker_parent":pin(service.BROKER.parent)},
            "pins":{"/":pin(service.ROOT),"/usr":pin(Path("/usr")),
             "/data":pin(service.DATA),str(service.INNER_BROKER):pin(service.BROKER),str(service.CONFIG):pin(service.CONFIG_SOURCE)}}
