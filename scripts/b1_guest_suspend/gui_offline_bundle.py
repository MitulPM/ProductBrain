"""Private offline guest installation contract; no acquisition or launch.

The caller must supply the already authenticated signed-image manifest and
Ubuntu InRelease/Packages bytes. This module verifies and stages only the
exact signed additions and exact same-build candidate in disposable guest
qualification. Nothing in the ordinary product or CI imports it.
"""
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

SUITES={"noble","noble-updates","noble-security"}
COMPONENTS={"main","universe"}
ARCHS={"amd64","all"}
NAME=re.compile(r"[a-z0-9][a-z0-9+.-]{0,127}")
VERSION=re.compile(r"[0-9A-Za-z][0-9A-Za-z.+:~_-]{0,159}")
SHA=re.compile(r"[a-f0-9]{64}")
MAX_STATUS=2*1024**2
MAX_PACKAGE=128*1024**2
MAX_INDEX=128*1024**2
MAX_BUNDLE=512*1024**2
MAX_PACKAGES=200
MAX_INSTALLED_KIB=2*1024**2
if __package__:
    from .pinned_ubuntu_keyring import snapshot as stock_keyring_snapshot
else:
    from pinned_ubuntu_keyring import snapshot as stock_keyring_snapshot
REQUIRED_TOOLS={"xvfb","xauth","xdotool","openbox","x11-utils","python3-pyatspi","at-spi2-core","libatk-adaptor"}


class Held(ValueError):pass


def require(ok):
    if not ok:raise Held("offline package bundle held")


def digest(path,limit):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and path.resolve()==path and 0<info.st_size<=limit)
    with path.open("rb") as fp:
        start=os.fstat(fp.fileno())
        require((start.st_dev,start.st_ino,start.st_size)==(info.st_dev,info.st_ino,info.st_size))
        h=hashlib.file_digest(fp,"sha256").hexdigest()
        end=os.fstat(fp.fileno())
    after=path.lstat()
    sig=lambda p:(p.st_dev,p.st_ino,p.st_uid,p.st_mode,p.st_nlink,p.st_size,p.st_mtime_ns,p.st_ctime_ns)
    require(sig(info)==sig(end)==sig(after))
    return h,info.st_size


def deb822(raw):
    """Parse exact fields; multiline values retained, duplicate keys denied."""
    require(type(raw) is bytes and len(raw)<=MAX_INDEX and b"\x00" not in raw)
    current={};last=None
    for line in raw.decode("utf-8","strict").splitlines():
        if not line:
            if current:yield current;current={};last=None
        elif line[0] in " \t":
            require(last is not None)
            current[last]+="\n"+line[1:]
        else:
            key,sep,value=line.partition(":")
            require(sep==":" and re.fullmatch(r"[A-Za-z0-9-]+",key) and key not in current)
            current[key]=value.lstrip(" ");last=key
    if current:yield current


def identity(row):
    name,version,arch=(row[k] for k in ("Package","Version","Architecture"))
    require(NAME.fullmatch(name) and VERSION.fullmatch(version) and arch in ARCHS)
    return (name,version,arch)


def release_hashes(raw,suite,now):
    entries=list(deb822(raw));require(len(entries)==1 and suite in SUITES)
    row=entries[0]
    require(row.get("Origin")=="Ubuntu" and row.get("Suite")==suite and row.get("Codename")=="noble")
    date=parsedate_to_datetime(row["Date"])
    require(date.tzinfo is not None and date<=now+timedelta(minutes=5))
    if "Valid-Until" in row:
        expiry=parsedate_to_datetime(row["Valid-Until"]);require(expiry.tzinfo is not None and now<=expiry)
    else:
        # Ubuntu's current signed updates/security Releases omit Valid-Until.
        # Preserve a strict local freshness window rather than accept arbitrary
        # old signed update metadata. Stable noble has a fixed release date.
        require(suite=="noble" or now-date<=timedelta(days=7))
    hashes={}
    for line in row["SHA256"].splitlines():
        if not line.strip():continue
        fields=line.split();require(len(fields)==3)
        h,size,path=fields
        require(SHA.fullmatch(h) and size.isdigit() and path not in hashes)
        hashes[path]=(h,int(size))
    return hashes


def authenticated_index(inrelease,index,suite,component,now,temporary):
    require(component in COMPONENTS and suite in SUITES)
    digest(inrelease,1024**2);actual=digest(index,MAX_INDEX)
    # APT cache compression is not an authenticity source. Require signed
    # uncompressed Packages hash, independently checked against actual bytes.
    output=temporary/(suite+"-"+component+".release")
    require(not output.exists())
    env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(temporary)}
    with stock_keyring_snapshot(temporary,"archive") as keyring:
        subprocess.run(["/usr/bin/gpgv","--keyring",str(keyring),"--output",str(output),str(inrelease)],
                       capture_output=True,check=True,timeout=20,env=env)
    require(output.stat().st_size<=1024**2)
    hashes=release_hashes(output.read_bytes(),suite,now)
    require(hashes.get(component+"/binary-amd64/Packages")==actual)
    return index.read_bytes()


def stock_index(raw,selected=None):
    results={}
    for row in deb822(raw):
        # All entries in selected amd64 index must have exact package metadata.
        key=identity(row)
        if selected is not None and key not in selected:continue
        sha=row["SHA256"];size=row["Size"];installed=row["Installed-Size"]
        require(SHA.fullmatch(sha) and size.isdigit() and installed.isdigit() and key not in results)
        results[key]=(sha,int(size),int(installed))
    return results


def exact_stock(stock,indexes):
    """Stock bytes may come only from exact signed index metadata."""
    require(type(stock) is list and 0<len(stock)<=MAX_PACKAGES)
    keys=set();total=0;installed=0;names=set()
    for row in stock:
        require(type(row) is dict and set(row)=={"name","version","arch","sha256","size","installed_kib","index","file"})
        key=(row["name"],row["version"],row["arch"])
        require(type(key[0]) is str and NAME.fullmatch(key[0]) and type(key[1]) is str and VERSION.fullmatch(key[1]) and key[2] in ARCHS)
        require(key not in keys and key[0] not in names and type(row["size"]) is int and 0<row["size"]<=MAX_PACKAGE
                and type(row["installed_kib"]) is int and row["installed_kib"]>=0 and SHA.fullmatch(row["sha256"]))
        require(type(row["index"]) is str and row["index"] in indexes)
        require(indexes[row["index"]].get(key)==(row["sha256"],row["size"],row["installed_kib"]))
        require(row["file"]==row["sha256"]+".deb")
        keys.add(key);names.add(key[0]);total+=row["size"];installed+=row["installed_kib"]
    require(total<=MAX_BUNDLE and installed<=MAX_INSTALLED_KIB)
    return keys


def baseline_manifest(raw):
    require(type(raw) is bytes and 0<len(raw)<=1024**2)
    result={}
    for line in raw.decode("ascii","strict").splitlines():
        fields=line.split();require(len(fields)==2)
        name,version=fields;name,sep,arch=name.partition(":")
        require(NAME.fullmatch(name) and VERSION.fullmatch(version) and (not sep or arch in ARCHS) and name not in result)
        result[name]=(version,arch if sep else None)
    require(result)
    return result


def installed_status(raw):
    require(type(raw) is bytes and 0<len(raw)<=2*1024**2)
    result={}
    for line in raw.decode("ascii","strict").splitlines():
        fields=line.split("\t");require(len(fields)==4)
        name,version,arch,status=fields
        # Uninstalled config-only packages are not admitted as installed.
        require(status=="ii " and arch in ARCHS and VERSION.fullmatch(version))
        name,sep,suffix=name.partition(":")
        require(NAME.fullmatch(name) and (not sep or suffix==arch) and name not in result)
        result[name]=(version,arch)
    return result


def exact_baseline(expected,actual):
    require(set(actual)==set(expected))
    require(all(actual[name][0]==version and (arch is None or actual[name][1]==arch)
                for name,(version,arch) in expected.items()))


def raw_status_identities(raw, expected):
    require(type(raw) is bytes and 0<len(raw)<=MAX_STATUS)
    actual={}
    for row in deb822(raw):
        require(row.get("Status")=="install ok installed")
        name,version,arch=identity(row)
        require(name not in actual)
        actual[name]=(version,arch)
    exact_baseline(expected,actual)
    return actual


def exact_additions(base,stock,candidate):
    require(type(candidate) is tuple and len(candidate)==3 and candidate[0]=="product-brain" and candidate[1]=="0.0.3" and candidate[2]=="amd64")
    planned={name:(version,arch) for name,version,arch in stock|{candidate}}
    require(len(planned)==len(stock)+1 and not(set(planned)&set(base)))
    require(REQUIRED_TOOLS<=set(base)|set(planned))
    return planned


def private_apt_config(root,source,lists,status,archives):
    """Set the initial APT config before system fragments can be loaded."""
    require(root.resolve()==root and root.is_dir() and root.stat().st_uid==os.geteuid())
    parts=root/"apt-conf-parts";parts.mkdir(mode=0o700)
    main=root/"apt-main.empty";main.touch(mode=0o600)
    sourceparts=root/"apt-source-parts";sourceparts.mkdir(mode=0o700)
    state=root/"apt-state";state.mkdir(mode=0o700)
    cache=root/"apt-cache";cache.mkdir(mode=0o700)
    logs=root/"apt-logs";logs.mkdir(mode=0o700)
    config=root/"apt-bootstrap.conf"
    values={"Dir::Etc::parts":parts,"Dir::Etc::main":main,"Dir::Etc::sourcelist":source,
            "Dir::Etc::sourceparts":sourceparts,"Dir::State":state,"Dir::State::lists":lists,
            "Dir::State::status":status,"Dir::State::extended_states":state/"extended_states",
            "Dir::Cache":cache,"Dir::Cache::archives":archives,"Dir::Log":logs}
    with config.open("x") as fp:
        for key,path in values.items():
            require(path.is_absolute() and not any(ch in str(path) for ch in ('"','\n','\r','\\')))
            fp.write(f'{key} "{path}";\n')
    config.chmod(0o600)
    return config,values


def validate_apt_dump(raw,values):
    require(type(raw) is bytes and len(raw)<=1024**2)
    lines=raw.decode("utf-8","strict").splitlines()
    for key,path in values.items():
        require(sum(row==f'{key} "{path}";' for row in lines)==1)
    require(not any(re.search(r"(?:Pre|Post)-Invoke|Pre-Install-Pkgs",row,re.I) for row in lines))


def simulated_plan(raw,additions):
    """Only fresh installs, exact versions and names; no removals/upgrades."""
    require(type(raw) is bytes and len(raw)<=1024**2)
    observed={}
    for line in raw.decode("utf-8","strict").splitlines():
        if line.startswith(("Remv ","Purg ")):raise Held("offline package removals held")
        if not line.startswith("Inst "):continue
        match=re.fullmatch(r"Inst ([a-z0-9+.-]+)(?::(amd64|all))? \(([^ )]+)(?: [^)]*)?\)(?: \[[^]]*\])?",line)
        require(match is not None)  # [oldversion] upgrade grammar is rejected.
        name,arch,version=match.groups();require(name not in observed and name in additions)
        expected_version,expected_arch=additions[name]
        require(version==expected_version and (arch is None or arch==expected_arch))
        observed[name]=(expected_version,expected_arch)
    require(observed==additions)
    return observed
