"""Single-use same-job signed image handoff, no network or persistent sharing.

The stock verifier is mandatory again at consumption. The source guest and
mandatory native checks do not opt in. No public artifact or credentials.
"""
import json
import os
from pathlib import Path
import re
import stat
import sys

FLAG='PB_B1_SIGNED_IMAGE_REUSE_REVIEWED'
REUSE_REVIEWED=True
CACHE='pb-b1-signed-image-reuse'
IMAGE='ubuntu-24.04-server-cloudimg-amd64.img'
MANIFEST='ubuntu-24.04-server-cloudimg-amd64.manifest'
FILES=('SHA256SUMS','SHA256SUMS.gpg',MANIFEST,IMAGE)
BINDING='binding.json'
SHA=re.compile(r'[a-f0-9]{64}\Z')


class Held(ValueError):pass


def require(ok):
    if not ok:raise Held('signed image reuse held')


def requested():
    if os.environ.get(FLAG)!='1':return False
    require(REUSE_REVIEWED is True)
    return True


def binding(env):
    fields={'candidate':env.get('GITHUB_SHA'),'run':env.get('GITHUB_RUN_ID'),
            'attempt':env.get('GITHUB_RUN_ATTEMPT'),'job':env.get('GITHUB_JOB')}
    require(env.get('GITHUB_ACTIONS')=='true' and env.get('RUNNER_ENVIRONMENT')=='github-hosted' and
            env.get('GITHUB_EVENT_NAME')=='pull_request' and env.get('GITHUB_REPOSITORY')=='MitulPM/ProductBrain')
    require(type(fields['candidate'])is str and re.fullmatch(r'[0-9a-f]{40}',fields['candidate']) and
            all(type(fields[k])is str and re.fullmatch(r'[1-9][0-9]{0,19}',fields[k]) for k in ('run','attempt')) and fields['job']=='linux-desktop')
    return fields


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode('ascii')


def directory(path,runner):
    path=Path(path);info=path.lstat()
    require(path.resolve()==path and path.parent==runner and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700)
    return path


def file_identity(path,limit,*,immutable=True):
    info=path.lstat()
    require(path.resolve()==path and stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1 and
            0<info.st_size<=limit and not info.st_mode&0o022 and (not immutable or stat.S_IMODE(info.st_mode)==0o400))
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def metadata(cache):
    file=cache/BINDING;before=file_identity(file,4096)
    with file.open('rb') as f:
        info=os.fstat(f.fileno());require((info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)==before)
        raw=f.read(4097)
    require(len(raw)==before[2] and file_identity(file,4096)==before)
    def unique(pairs):
        result={}
        for key,value in pairs:require(key not in result);result[key]=value
        return result
    try:value=json.loads(raw,object_pairs_hook=unique)
    except (UnicodeError,ValueError,RecursionError):raise Held('signed image reuse held') from None
    require(type(value)is dict and set(value)=={'binding','image_sha256','virtual_limit'} and canonical(value)==raw and
            type(value['image_sha256'])is str and SHA.fullmatch(value['image_sha256']) and
            type(value['virtual_limit'])is int and 128*1024**2<value['virtual_limit']<=8*1024**3+128*1024**2)
    return value


def move_file(source,target,name,*,immutable=True):
    limit=800*1024**2 if name==IMAGE else 65536
    src=source/name;dst=target/name;before=file_identity(src,limit,immutable=immutable)
    require(not dst.exists() and not dst.is_symlink())
    # Same RUNNER_TEMP filesystem, atomic rename (no 800 MiB copy/download).
    os.rename(src,dst)
    dst.chmod(0o400)
    require(file_identity(dst,limit)[:4]==before[:4] and not src.exists())


def publish(root,runner,env,verify):
    """Only after first optional real guest terminated cleanly; one producer."""
    who=binding(env);root=directory(root,runner)
    image,limit=verify(root);require(type(image)is str and SHA.fullmatch(image) and type(limit)is int)
    cache=runner/CACHE;pending=runner/(CACHE+".pending")
    require(not cache.exists() and not cache.is_symlink())
    pending.mkdir(mode=0o700);directory(pending,runner)
    try:
        for name in FILES:move_file(root,pending,name,immutable=name==IMAGE)
        row={'binding':who,'image_sha256':image,'virtual_limit':limit}
        fd=os.open(pending/BINDING,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o400)
        with os.fdopen(fd,'wb') as f:f.write(canonical(row))
        require(set(p.name for p in pending.iterdir())==set(FILES)|{BINDING} and metadata(pending)==row)
        require(not cache.exists() and not cache.is_symlink())
        # Publish complete exact private handoff atomically. A killed optional
        # producer cannot expose a partly moved cache to the consumer.
        os.rename(pending,cache)
    except Exception:
        # Only this invocation's newly created fixed files; never arbitrary dirs.
        if pending.exists():
            for name in (*FILES,BINDING):
                path=pending/name
                if path.exists() and path.is_file() and not path.is_symlink():path.unlink()
            pending.rmdir()
        raise
    return True


def consume(root,runner,env,verify):
    """Single consumer; exact same job and full stock verification again."""
    who=binding(env);root=directory(root,runner);cache=directory(runner/CACHE,runner)
    require(set(p.name for p in cache.iterdir())==set(FILES)|{BINDING})
    row=metadata(cache);require(row['binding']==who)
    require(all(not (root/name).exists() and not (root/name).is_symlink() for name in FILES))
    try:
        for name in FILES:move_file(cache,root,name)
        (cache/BINDING).unlink();cache.rmdir()
        actual=verify(root);require(actual==(row['image_sha256'],row['virtual_limit']))
        return actual
    except Exception:
        # No retry/download fallback. Remaining cache has no valid admission.
        for name in (*FILES,BINDING):
            path=cache/name
            if path.exists() and path.is_file() and not path.is_symlink():path.unlink()
        if cache.exists():cache.rmdir()
        raise


def discard(runner,env):
    """Future always/skip cleanup; only exact current same-job private cache."""
    cache=runner/CACHE
    if not cache.exists() and not cache.is_symlink():return False
    cache=directory(cache,runner);who=binding(env)
    require(set(p.name for p in cache.iterdir())==set(FILES)|{BINDING} and metadata(cache)['binding']==who)
    for name in FILES:file_identity(cache/name,800*1024**2 if name==IMAGE else 65536)
    for name in (*FILES,BINDING):(cache/name).unlink()
    cache.rmdir();return True


if __name__=="__main__":
    try:
        require(len(sys.argv)==3 and sys.argv[1]=="--publish" and requested())
        import host
        # First guest is already complete. Exact same-job binding and private
        # source directory remain decisive; no acquisition or new VM.
        runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        publish(Path(sys.argv[2]),runner,os.environ,lambda path:host.verify_image(path,check_reserve=False))
    except Exception:
        raise SystemExit(1) from None
