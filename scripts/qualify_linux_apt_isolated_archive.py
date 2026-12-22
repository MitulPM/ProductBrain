"""Controlled official Ubuntu alternative, without rewriting original APT sources.

Only the exact official Ubuntu-keyring noble entries of the vetted runner source
inventory are copied. Original URIs are never used or printed. Other source
entries are not consulted by the private APT acquisition or install.
"""
from pathlib import Path
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections import Counter

KEY = b"/usr/share/keyrings/ubuntu-archive-keyring.gpg"
SUITES = frozenset({b"noble", b"noble-updates", b"noble-security", b"noble-backports"})
COMPONENTS = frozenset({b"main", b"restricted", b"universe", b"multiverse"})
TYPES = frozenset({b"deb", b"deb-src"})
FIELDS = {b"types",b"uris",b"suites",b"components",b"signed-by",b"architectures",b"enabled"}
PACKAGES = ("libwebkit2gtk-4.1-dev","libxdo-dev","libssl-dev","libayatana-appindicator3-dev",
            "librsvg2-dev","xvfb","xauth","dbus-x11","python3-pyatspi","xdotool","openbox","x11-utils","bubblewrap")


def words(value: bytes, allowed, *, require=True):
    parts=value.split()
    if (require and not parts) or len(parts)!=len(set(parts)) or any(p not in allowed for p in parts):
        raise ValueError("Unsupported or duplicate official Ubuntu policy value.")
    return parts


def deb822_entries(data):
    for block in re.split(rb"\r?\n[ \t]*\r?\n",data):
        fields={}
        current=None
        for line in block.splitlines():
            line=line.split(b"#",1)[0]
            if not line.strip():
                continue
            if line.startswith((b" ",b"\t")):
                if current is None:
                    raise ValueError("Malformed source continuation; canary refused.")
                fields[current]+=b" "+line.strip()
                continue
            name,sep,value=line.partition(b":")
            current=name.lower()
            if not sep or current in fields:
                raise ValueError("Malformed or duplicate source field; canary refused.")
            fields[current]=value.strip()
        if fields:
            yield fields


def classic_entries(data):
    for line in data.splitlines():
        active=line.split(b"#",1)[0].strip()
        if not active:
            continue
        parsed=re.fullmatch(rb"(deb|deb-src)[ \t]+(?:\[([^]]*)\][ \t]+)?([^ \t]+)[ \t]+([^ \t]+)[ \t]+(.+)",active)
        if not parsed:
            raise ValueError("Malformed classic source declaration; canary refused.")
        kind,options,uri,suite,components=parsed.groups()
        fields={b"types":kind,b"uris":uri,b"suites":suite,b"components":components}
        for option in (options or b"").split():
            name,sep,value=option.partition(b"=")
            name=b"architectures" if name==b"arch" else name
            if not sep or name in fields:
                raise ValueError("Malformed or duplicate classic source option; canary refused.")
            fields[name]=value.replace(b",",b" ") if name==b"architectures" else value
        yield fields


def controlled_sources(inputs):
    """Pure bounded projection: preserve policy, replace only URI in private copy."""
    selected=[]; suite_counts=Counter(); components=Counter(); ignored=0
    for deb822,data in inputs:
        for fields in (deb822_entries(data) if deb822 else classic_entries(data)):
            if fields.get(b"enabled",b"yes").lower()==b"no":
                continue
            if fields.get(b"signed-by")!=KEY:
                ignored+=1
                continue
            if not set(fields)<=FIELDS or fields.get(b"enabled",b"yes").lower()!=b"yes":
                raise ValueError("Official Ubuntu source uses an unsupported policy field; no projection.")
            types=words(fields.get(b"types",b""),TYPES)
            if b"deb" not in types or not fields.get(b"uris"):
                raise ValueError("Unsupported Ubuntu binary source declaration.")
            suites=words(fields.get(b"suites",b""),SUITES)
            comps=words(fields.get(b"components",b""),COMPONENTS)
            arch=None
            if b"architectures" in fields:
                arch=words(fields[b"architectures"],{b"amd64",b"all"})
                if b"amd64" not in arch:
                    raise ValueError("Existing architecture policy does not include amd64.")
            for suite in suites:
                suite_counts[suite]+=1
            components.update(comps)
            selected.append((types,suites,comps,arch))
    # Exact observed shape: two independently keyring-bound Ubuntu entries,
    # exactly once per noble suite. No policy guess or synthesized additions.
    if len(selected)!=2 or set(suite_counts)!=SUITES or any(n!=1 for n in suite_counts.values()):
        raise ValueError("Runner Ubuntu source count or suite topology differs from the vetted policy.")
    blocks=[]
    for types,suites,comps,arch in selected:
        for security,uri in ((False,b"https://archive.ubuntu.com/ubuntu/"),(True,b"https://security.ubuntu.com/ubuntu/")):
            group=[suite for suite in suites if (suite==b"noble-security")==security]
            if not group:
                continue
            item=[b"Types: "+b" ".join(types),b"URIs: "+uri,b"Suites: "+b" ".join(group),
                  b"Components: "+b" ".join(comps),b"Signed-By: "+KEY]
            if arch is not None:
                item.append(b"Architectures: "+b" ".join(arch))
            blocks.append(b"\n".join(item))
    summary={"official_entries":len(selected),"ignored_entries":ignored,"projected_entries":len(blocks)}
    summary.update(("component_"+c.decode("ascii"),components[c]) for c in sorted(COMPONENTS))
    return b"\n\n".join(blocks)+b"\n",summary


def safe_read(path, *, max_size=65536):
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
            or info.st_mode & 0o022 or info.st_size>max_size):
        raise ValueError("Unsafe source or Ubuntu keyring file; controlled acquisition refused.")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as handle:
        after=os.fstat(handle.fileno())
        if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
            raise ValueError("Source configuration changed before reading.")
        value=handle.read(max_size+1)
    if len(value)!=info.st_size:
        raise ValueError("Source configuration changed during reading.")
    return value


def input_sources():
    directory=Path("/etc/apt/sources.list.d")
    if directory.is_symlink():
        raise ValueError("Unsafe source directory.")
    paths=[Path("/etc/apt/sources.list")]
    paths.extend(sorted(p for p in directory.iterdir() if p.suffix in {".sources",".list"}))
    if len(paths)>64:
        raise ValueError("Too many source files; controlled acquisition refused.")
    result=[]
    for path in paths:
        try:
            source=safe_read(path)
        except FileNotFoundError:
            continue
        result.append((path.suffix==".sources",source))
    return result


def apt_options(root):
    # No changes to original preferences, pins, dpkg status or APT trust.
    # The install uses the identical lists/cache and never acquires more bytes.
    values={
        "Dir::Etc::sourcelist":root/"ubuntu.sources",
        "Dir::Etc::sourceparts":root/"empty-sourceparts",
        "Dir::State::lists":root/"lists",
        "Dir::Cache::archives":root/"archives",
        "Dir::Cache::pkgcache":root/"pkgcache.bin",
        "Dir::Cache::srcpkgcache":root/"srcpkgcache.bin",
        "Acquire::http::Timeout":"12","Acquire::https::Timeout":"12","Acquire::Retries":"1",
        "Acquire::Languages":"none","APT::Update::Error-Mode":"any",
        "Acquire::AllowInsecureRepositories":"false","Acquire::AllowDowngradeToInsecureRepositories":"false",
        "APT::Get::AllowUnauthenticated":"false","Acquire::Check-Valid-Until":"true","Acquire::Check-Date":"true",
    }
    return [arg for key,value in values.items() for arg in ("-o",f"{key}={value}")]


def observed_downloads(update,download):
    official=rb"https://(?:archive|security)\.ubuntu\.com/ubuntu/?"
    index=len(re.findall(rb"(?m)^Get:[0-9]+ "+official+rb" [^ ]+ InRelease(?: |$)",update))
    packages=len(re.findall(rb"(?m)^Get:[0-9]+ "+official+rb" [^ ]+ (?:amd64|all) [a-z0-9][a-z0-9.+-]* (?:amd64|all) [^ ]+ \[[^]]+\]",download))
    # Both archive and security metadata must have been retrieved freshly.
    archive=bool(re.search(rb"(?m)^Get:[0-9]+ https://archive\.ubuntu\.com/ubuntu/? [^ ]+ InRelease(?: |$)",update))
    security=bool(re.search(rb"(?m)^Get:[0-9]+ https://security\.ubuntu\.com/ubuntu/? noble-security InRelease(?: |$)",update))
    return index,packages,archive and security


def capture(args):
    # No raw source URLs or server errors in public CI diagnostics.
    result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False,
                          env={**os.environ,"LC_ALL":"C"})
    return result.returncode,result.stdout


def qualify(source):
    # Root-only fresh private state and archive cache, traversable by _apt.
    # The root-owned directories are non-writable by other users.
    with tempfile.TemporaryDirectory(prefix="productbrain-apt-alternative-",dir="/var/tmp") as name:
        root=Path(name); root.chmod(0o711)
        for child in ("empty-sourceparts","lists","archives"):
            (root/child).mkdir(mode=0o755)
        file=root/"ubuntu.sources"
        fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        with os.fdopen(fd,"wb") as handle:
            handle.write(source)
        options=apt_options(root)
        apt=["/usr/bin/apt-get",*options]
        code,update=capture(["/usr/bin/timeout","--kill-after=5s","125s",*apt,"update"])
        print(f"APT private signed-index status={code}",flush=True)
        if code:
            return False
        code,download=capture(["/usr/bin/timeout","--kill-after=5s","175s",*apt,"-y","--download-only",
                               "--no-install-recommends","install",*PACKAGES])
        idx,pkg,both=observed_downloads(update,download)
        print(f"APT private acquisition: status={code}, signed-index downloads={idx}, package downloads={pkg}, archive+security={both}",flush=True)
        if code or not both or not pkg or not any((root/"archives").glob("*.deb")):
            return False
        # No-download install using precisely the same source, list and cache.
        code,_=capture([*apt,"-y","--no-download","--no-install-recommends","install",*PACKAGES])
        if code:
            print(f"APT private no-download install status={code}",flush=True)
            return False
        for package in PACKAGES:
            status=subprocess.run(["/usr/bin/dpkg-query","-W","-f=${db:Status-Abbrev}",package],
                                  check=False,capture_output=True)
            if status.returncode or status.stdout!=b"ii ":
                return False
    return True


def main():
    if os.geteuid()!=0 or sys.argv[1:]!=["--controlled-alternative"]:
        raise SystemExit("Controlled hosted root invocation required.")
    try:
        safe_read(Path(KEY.decode("ascii")),max_size=1048576)
        source,summary=controlled_sources(input_sources())
    except (ValueError,OSError) as error:
        # ValueError texts are fixed categories; OSError may contain paths.
        raise SystemExit(str(error) if isinstance(error,ValueError) else "Unable to safely inspect source policy.")
    print("APT projected source policy: "+", ".join(f"{k}={v}" for k,v in summary.items()),flush=True)
    if not qualify(source):
        raise SystemExit("Controlled signed official alternative acquisition remains unverified.")
    print("PRODUCTBRAIN_APT_ISOLATED_SIGNED_ALTERNATIVE_INSTALL_PASS",flush=True)


if __name__=="__main__":
    main()
