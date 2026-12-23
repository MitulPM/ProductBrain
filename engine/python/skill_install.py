"""Project-local skill staging: exact directory identity, no host settings or grants."""
from contextlib import ExitStack
import ctypes
from difflib import unified_diff
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from uuid import uuid4

HOSTS={"codex":".agents/skills","claude-code":".claude/skills"}
ASSETS=("SKILL.md","references/read.md","references/unavailable.md")
BUNDLE=Path(__file__).parent/"agent_skill/productbrain"
RECEIPT=".productbrain-install.json"
VERSION="1"
MAX=65536
_DIRECTORY=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC


def pack(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))


def digest(data):
    return sha256(data).hexdigest()


def reject_links(path):
    if any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError("linked paths are not supported")


def small_read(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("configuration changed")
    with path.open("rb") as stream:data=stream.read(MAX+1)
    if len(data)>MAX:raise ValueError("configuration changed")
    return data


def _identity(info):
    return (info.st_dev,info.st_ino,info.st_uid,stat.S_IMODE(info.st_mode))


def _owned_dir(info):
    return stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and not stat.S_IMODE(info.st_mode)&0o022


def _named(parent,name):
    try:return os.stat(name,dir_fd=parent,follow_symlinks=False)
    except FileNotFoundError:return None


def _directory(stack,parent,name):
    before=_named(parent,name)
    if before is None:raise FileNotFoundError(name)
    if stat.S_ISLNK(before.st_mode):raise ValueError("linked paths are not supported")
    if not _owned_dir(before):raise ValueError("choose owner-controlled skill directories")
    fd=os.open(name,_DIRECTORY,dir_fd=parent);stack.callback(os.close,fd)
    opened=os.fstat(fd);after=_named(parent,name)
    if after is None or not _owned_dir(opened) or _identity(opened)!=_identity(before) or _identity(after)!=_identity(opened):
        raise ValueError("skill directory identity changed")
    return fd


def _root(stack,project):
    path=Path(project)
    if not path.is_absolute() or ".." in path.parts or path==Path("/") or not path.is_dir():
        raise ValueError("choose an existing absolute project directory")
    reject_links(path)
    if path.resolve(strict=True)!=path:raise ValueError("linked paths are not supported")
    before=path.lstat()
    if not _owned_dir(before):raise ValueError("choose an owner-controlled project")
    fd=os.open(path,_DIRECTORY);stack.callback(os.close,fd)
    if not _owned_dir(os.fstat(fd)) or _identity(os.fstat(fd))!=_identity(before) or _identity(path.lstat())!=_identity(before):
        raise ValueError("project directory identity changed")
    return path,fd


def _walk(stack,rootfd,parts,*,create=False,created=None):
    fds=[rootfd];identities=[]
    for name in parts:
        parent=fds[-1]
        if _named(parent,name) is None:
            if not create:
                identities.extend([None]*(len(parts)-len(identities)))
                return fds,identities
            os.mkdir(name,0o700,dir_fd=parent)
            newborn=_named(parent,name)
            if newborn is None or not _owned_dir(newborn):raise ValueError("new host folder identity unavailable")
            if created is not None:created.append((parent,name,_identity(newborn)))
        child=_directory(stack,parent,name)
        fds.append(child);identities.append(_identity(os.fstat(child)))
    return fds,identities


def _verify_chain(root,fds,parts):
    if root.resolve(strict=True)!=root or _identity(root.lstat())!=_identity(os.fstat(fds[0])):
        raise ValueError("project directory identity changed")
    for parent,child,name in zip(fds,fds[1:],parts):
        current=_named(parent,name)
        if current is None or not _owned_dir(current) or _identity(current)!=_identity(os.fstat(child)):
            raise ValueError("skill directory identity changed")


def _legacy(rootfd,host):
    present=[];states=[]
    for location in dict.fromkeys((HOSTS[host],".codex/skills","skills")):
        path=location+"/productbrain-graph"
        try:
            with ExitStack() as stack:
                fds,ids=_walk(stack,rootfd,location.split("/"))
                if None in ids:
                    states.append((path,"absent",None));continue
                info=_named(fds[-1],"productbrain-graph")
                states.append((path,"present" if info is not None else "absent",_identity(info) if info is not None else None))
                if info is not None:present.append(path)
        except (OSError,ValueError):
            # An unrelated linked/inaccessible host path is never traversed.
            states.append((path,"uninspected",None))
    return present,states


def _plan(root,rootfd,host):
    if host not in HOSTS:raise ValueError("choose codex or claude-code")
    parts=HOSTS[host].split("/")
    with ExitStack() as stack:
        fds,ids=_walk(stack,rootfd,parts)
        target_present=None if None in ids else _named(fds[-1],"productbrain")
        if target_present is not None and stat.S_ISLNK(target_present.st_mode):raise ValueError("linked paths are not supported")
        legacy,legacy_states=_legacy(rootfd,host)
        assets={name:small_read(BUNDLE/name) for name in ASSETS}
        base={"version":VERSION,"host":host,"project":str(root),
              "project_identity":_identity(os.fstat(rootfd)),"parent_identities":ids,"legacy_state":legacy_states,
              "legacy":legacy,"files":{name:digest(data) for name,data in assets.items()}}
        return root/HOSTS[host]/"productbrain",assets,base,target_present is not None


def plan(host,project):
    with ExitStack() as stack:
        root,fd=_root(stack,project)
        target,assets,base,_=_plan(root,fd,host)
        return root,target,assets,base


def receipt(base):
    # Version-one receipt remains byte compatible with already installed
    # unchanged copies; preview tokens additionally bind live directory IDs.
    return {key:base[key] for key in ("version","host","project","files")}


def relative_changes(root,target,assets,base,*,remove=False):
    result={}
    for name,data in {**assets,RECEIPT:(pack(receipt(base))+"\n").encode()}.items():
        path=str((target/name).relative_to(root))
        empty=[];lines=data.decode("utf-8").splitlines(True)
        result[path]="".join(unified_diff(lines if remove else empty,empty if remove else lines,
                         fromfile=path if remove else "/dev/null",tofile="/dev/null" if remove else path))
    return result


def _rename_noreplace(parent,old,new):
    # Linux atomic no-replace publication. Never emulate via a path-based
    # check followed by rename on a platform without the actual primitive.
    try:rename=ctypes.CDLL(None,use_errno=True).renameat2
    except AttributeError:raise OSError("atomic no-replace folder publication unavailable") from None
    rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    rename.restype=ctypes.c_int
    if rename(parent,os.fsencode(old),parent,os.fsencode(new),1)!=0:
        raise OSError(ctypes.get_errno(),"skill publication was not possible")


def _write(parent,name,data,created):
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent)
    with os.fdopen(fd,"wb") as stream:
        created.append((parent,name,_identity(os.fstat(stream.fileno()))))
        stream.write(data);stream.flush();os.fsync(stream.fileno())


def _read(parent,name):
    before=_named(parent,name)
    if (before is None or not stat.S_ISREG(before.st_mode) or before.st_uid!=os.geteuid()
            or before.st_nlink!=1 or stat.S_IMODE(before.st_mode)&0o022 or before.st_size>MAX):
        raise ValueError("skill files changed; no files removed")
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)
    with os.fdopen(fd,"rb") as stream:
        opened=os.fstat(stream.fileno())
        data=stream.read(MAX+1);after=os.fstat(stream.fileno());named=_named(parent,name)
    if (named is None or len(data)>MAX or len(data)!=before.st_size or _identity(opened)!=_identity(before)
            or _identity(after)!=_identity(before) or _identity(named)!=_identity(before)
            or opened.st_mtime_ns!=before.st_mtime_ns or after.st_mtime_ns!=before.st_mtime_ns
            or named.st_mtime_ns!=before.st_mtime_ns):
        raise ValueError("skill files changed; no files removed")
    return data,(_identity(before),before.st_mtime_ns,before.st_size)


def _inventory(targetfd,refsfd,assets,base):
    if (set(os.listdir(targetfd))!={"SKILL.md","references",RECEIPT}
            or set(os.listdir(refsfd))!={"read.md","unavailable.md"}):
        raise ValueError("skill files changed; no files removed")
    stored,stored_id=_read(targetfd,RECEIPT)
    if stored!=(pack(receipt(base))+"\n").encode():
        raise ValueError("receipt changed or version differs; no files removed")
    refs_named=_named(targetfd,"references")
    if refs_named is None or _identity(refs_named)!=_identity(os.fstat(refsfd)):
        raise ValueError("skill files changed; no files removed")
    result={RECEIPT:stored_id,"references":_identity(refs_named)}
    for name,data in assets.items():
        parent,leaf=(refsfd,name.split("/")[-1]) if "/" in name else (targetfd,name)
        actual,identity=_read(parent,leaf)
        if actual!=data:raise ValueError("skill files changed; no files removed")
        result[name]=identity
    return result


def _remove_created(created):
    for parent,name,identity in reversed(created):
        try:
            current=_named(parent,name)
            if current is not None and _identity(current)==identity:os.rmdir(name,dir_fd=parent)
        except OSError:pass # never remove a directory containing another person's data


def install(action,host,project,approval=None,*,expected_root=None):
    with ExitStack() as stack:
        root,rootfd=_root(stack,project)
        if expected_root is not None and tuple(expected_root)!=_identity(os.fstat(rootfd)):
            raise ValueError("selected project identity changed; choose it again")
        target,assets,base,target_exists=_plan(root,rootfd,host)
        parts=HOSTS[host].split("/")
        if action in {"preview","install"}:
            if target_exists:raise ValueError("productbrain already exists; nothing was replaced")
            confirmation=digest(pack(base).encode())
            if action=="preview":
                return {"state":"preview","confirmation":confirmation,"version":VERSION,"legacy_unchanged":base["legacy"],
                        "legacy_uninspected":[path for path,state,_ in base["legacy_state"] if state=="uninspected"],
                        "diff":relative_changes(root,target,assets,base),"host_settings_changed":False}
            if confirmation!=approval:raise ValueError("preview again and pass the exact confirmation")
            created=[];published=False;stage=None;written=[];refsfd=None
            try:
                fds,ids=_walk(stack,rootfd,parts,create=True,created=created)
                for old,new in zip(base["parent_identities"],ids):
                    if old is not None and old!=new:raise ValueError("preview again; skill directory changed")
                parent=fds[-1];_verify_chain(root,fds,parts)
                if _named(parent,"productbrain") is not None:raise ValueError("productbrain already exists; nothing was replaced")
                stage=".productbrain-stage-"+uuid4().hex
                os.mkdir(stage,0o700,dir_fd=parent)
                stagefd=_directory(stack,parent,stage)
                os.mkdir("references",0o700,dir_fd=stagefd)
                refsfd=_directory(stack,stagefd,"references")
                for name,data in {**assets,RECEIPT:(pack(receipt(base))+"\n").encode()}.items():
                    destination,leaf=(refsfd,name.split("/")[-1]) if "/" in name else (stagefd,name)
                    _write(destination,leaf,data,written)
                os.fsync(refsfd);os.fsync(stagefd)
                _inventory(stagefd,refsfd,assets,base)
                _verify_chain(root,fds,parts)
                after_legacy,after_states=_legacy(rootfd,host)
                if after_legacy!=base["legacy"] or after_states!=base["legacy_state"]:
                    raise ValueError("preview again; legacy skill presence changed")
                _rename_noreplace(parent,stage,"productbrain");published=True;os.fsync(parent)
                _verify_chain(root,fds,parts)
                result=_named(parent,"productbrain")
                if result is None or _identity(result)!=_identity(os.fstat(stagefd)):
                    raise OSError("installation could not be confirmed")
                return {"state":"installed","receipt":receipt(base),"legacy_unchanged":base["legacy"]}
            finally:
                if not published:
                    if stage is not None and 'stagefd' in locals():
                        for destination,leaf,identity in reversed(written):
                            try:
                                current=_named(destination,leaf)
                                if current is not None and _identity(current)==identity and stat.S_ISREG(current.st_mode):
                                    os.unlink(leaf,dir_fd=destination)
                            except OSError:pass
                        try:
                            if refsfd is not None:os.rmdir("references",dir_fd=stagefd)
                            named=_named(parent,stage)
                            if named is not None and _identity(named)==_identity(os.fstat(stagefd)):os.rmdir(stage,dir_fd=parent)
                        except OSError:pass
                    _remove_created(created)
        if action not in {"preview_uninstall","uninstall"}:
            raise ValueError("use preview, install, preview_uninstall, or uninstall")
        fds,ids=_walk(stack,rootfd,parts)
        if None in ids or not target_exists:raise ValueError("productbrain is not installed")
        parent=fds[-1]
        targetfd=_directory(stack,parent,"productbrain");refsfd=_directory(stack,targetfd,"references")
        inventory=_inventory(targetfd,refsfd,assets,base)
        confirmation=digest(pack({**base,"target_identity":_identity(os.fstat(targetfd)),"inventory":inventory}).encode())
        if action=="preview_uninstall":
            return {"state":"uninstall_preview","confirmation":confirmation,"version":VERSION,"receipt":receipt(base),
                    "legacy_unchanged":base["legacy"],"diff":relative_changes(root,target,assets,base,remove=True),
                    "host_settings_changed":False}
        if approval is not None and approval!=confirmation:raise ValueError("preview again; installed skill identity changed")
        _verify_chain(root,fds,parts)
        current=_named(parent,"productbrain")
        if current is None or _identity(current)!=_identity(os.fstat(targetfd)):
            raise ValueError("skill files changed; no files removed")
        quarantine=".productbrain-remove-"+uuid4().hex
        _rename_noreplace(parent,"productbrain",quarantine)
        try:
            isolated=_named(parent,quarantine)
            if isolated is None or _identity(isolated)!=_identity(os.fstat(targetfd)) or _inventory(targetfd,refsfd,assets,base)!=inventory:
                raise ValueError("skill files changed; no files removed")
        except (OSError,ValueError):
            try:_rename_noreplace(parent,quarantine,"productbrain")
            except OSError:raise ValueError("installation changed; private recovery directory retained") from None
            raise
        # Only the exact unchanged versioned files inside the held, isolated
        # target are removed, never shared parent directories or sibling skills.
        for name,data in {**assets,RECEIPT:(pack(receipt(base))+"\n").encode()}.items():
            location,leaf=(refsfd,name.split("/")[-1]) if "/" in name else (targetfd,name)
            actual,identity=_read(location,leaf)
            if actual!=data or identity!=inventory[name]:raise ValueError("skill files changed; private recovery directory retained")
            os.unlink(leaf,dir_fd=location)
        os.rmdir("references",dir_fd=targetfd)
        isolated=_named(parent,quarantine)
        if isolated is None or _identity(isolated)!=_identity(os.fstat(targetfd)):
            raise ValueError("uninstallation could not be confirmed")
        os.rmdir(quarantine,dir_fd=parent);os.fsync(parent)
        _verify_chain(root,fds,parts)
        return {"state":"uninstalled","version":VERSION,"legacy_unchanged":base["legacy"]}


def main(args):
    try:
        if len(args) not in (3,4) or (args[0]=="install" and len(args)!=4) or (args[0] not in {"install","uninstall"} and len(args)!=3):
            raise ValueError("use skill preview|install|preview_uninstall|uninstall HOST ABSOLUTE_PROJECT [CONFIRMATION]")
        print(pack(install(*args)));return 0
    except ValueError as error:
        print(pack({"state":"refused","reason":str(error)}));return 2
    except OSError:
        print(pack({"state":"unavailable","reason":"Could not access project skill files."}));return 5
