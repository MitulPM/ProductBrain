"""Read the exact dpkg status from a pre-authenticated disposable cloud image.

No mounting, root, package installation, network, or external publication.
Only fixed stock read-only filesystem commands inspect the private raw copy.
Unknown layout or metadata holds this optional GUI qualification.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import stat
import subprocess
import tempfile

if __package__:
    from .gui_offline_bundle import SHA, deb822, digest, exact_baseline, baseline_manifest, raw_status_identities, require
else:
    from gui_offline_bundle import SHA, deb822, digest, exact_baseline, baseline_manifest, raw_status_identities, require

MAX_IMAGE=800*1024**2
MAX_RAW=8*1024**3
MAX_STATUS=2*1024**2
SECTOR=512
ROOT_TYPES={"0fc63daf-8483-4772-8e79-3d69d8477de4","4f68bce3-e8cd-4db1-96e7-fbcaf984b709"}
STAGES=("tool_availability","image_geometry","image_conversion","partition_geometry","partition_label","sparse_root","root_inode","raw_identity")
GUID=re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",re.I)


def geometry(raw, size):
    require(type(size)is int and SECTOR*68<=size<=MAX_RAW and size%SECTOR==0)
    require(type(raw)is bytes and 0<len(raw)<=65536)
    def unique(pairs):
        result={}
        for key,value in pairs:
            require(key not in result);result[key]=value
        return result
    doc=json.loads(raw,object_pairs_hook=unique)
    require(type(doc)is dict and set(doc)=={"partitiontable"})
    table=doc["partitiontable"]
    require(type(table)is dict and table.get("label")=="gpt" and table.get("unit")=="sectors" and
            table.get("sectorsize")==SECTOR and type(table.get("id"))is str and GUID.fullmatch(table["id"]))
    first,last=table.get("firstlba"),table.get("lastlba")
    require(type(first)is int and type(last)is int and 34<=first<=last<=size//SECTOR-34)
    parts=table.get("partitions")
    require(type(parts)is list and 0<len(parts)<=128)
    ranges=[];guids=set();roots=[]
    for row in parts:
        require(type(row)is dict)
        start,count,kind,uid=(row.get(k) for k in ("start","size","type","uuid"))
        require(type(start)is int and type(count)is int and first<=start<=last and 0<count<=last-start+1)
        require(type(kind)is str and GUID.fullmatch(kind) and type(uid)is str and GUID.fullmatch(uid))
        uid=uid.lower();require(uid not in guids);guids.add(uid)
        ranges.append((start,start+count))
        if kind.lower() in ROOT_TYPES:roots.append((start*SECTOR,count*SECTOR,uid))
    bounds=sorted(ranges)
    require(all(a[1]<=b[0] for a,b in zip(bounds,bounds[1:])) and roots)
    return roots


def capture(args,env,timeout=15,maximum=65536,debugfs=False):
    # Fixed command outputs are not logged. Any unexpected debugfs stderr
    # matters because debugfs can report a lookup error with exit code zero.
    def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(maximum,maximum))
    with tempfile.TemporaryFile(dir=env["TMPDIR"]) as out, tempfile.TemporaryFile(dir=env["TMPDIR"]) as err:
        subprocess.run(args,stdout=out,stderr=err,check=True,timeout=timeout,env=env,preexec_fn=cap)
        out.seek(0);err.seek(0)
        stdout=out.read(maximum+1);stderr=err.read(4097)
    require(len(stdout)<=maximum and len(stderr)<=4096)
    if debugfs:
        require(re.fullmatch(rb"debugfs [0-9.]+ \([^\r\n]+\)\n",stderr))
    else:require(not stderr)
    return stdout


def root_partition(raw, image_size, env, phase=lambda _:None):
    # Stock sfdisk checks the GPT table. Never use offsets from filenames,
    # guessed partition number, or an unverified filesystem label.
    phase("partition_geometry")
    capture(["/usr/sbin/sfdisk","--verify",str(raw)],env)
    info=capture(["/usr/sbin/sfdisk","--json",str(raw)],env)
    candidates=[]
    roots=geometry(info,image_size)
    phase("partition_label")
    for offset,length,guid in roots:
        probe=capture(["/usr/sbin/blkid","-p","-O",str(offset),"-S",str(length),"-o","export",str(raw)],env)
        fields={}
        for line in probe.decode("ascii","strict").splitlines():
            key,sep,value=line.partition("=");require(sep and key not in fields);fields[key]=value
        if fields.get("TYPE")=="ext4" and fields.get("LABEL")=="cloudimg-rootfs":
            require(GUID.fullmatch(fields.get("UUID","")))
            candidates.append((offset,length,guid,fields["UUID"].lower()))
    require(len(candidates)==1)
    return candidates[0]


def copy_sparse(raw, part, offset, length):
    require(type(offset)is int and type(length)is int and 0<=offset and 0<length<=MAX_RAW)
    # Private sparse raw copy only; no device descriptors or filesystem mount.
    # Reject unsupported sparse extent queries, overlapping progress, short IO.
    with raw.open("rb",buffering=0) as src,part.open("xb") as dst:
        require(stat.S_ISREG(os.fstat(src.fileno()).st_mode) and offset+length<=os.fstat(src.fileno()).st_size)
        dst.truncate(length);pos=offset;end=offset+length
        while pos<end:
            try:data=os.lseek(src.fileno(),pos,os.SEEK_DATA)
            except OSError as exc:
                if exc.errno==errno.ENXIO:break  # ENXIO means no later data.
                raise
            require(data>=pos)
            if data>=end:break
            stop=min(os.lseek(src.fileno(),data,os.SEEK_HOLE),end)
            require(data<stop)
            src.seek(data);dst.seek(data-offset)
            remaining=stop-data
            while remaining:
                chunk=src.read(min(1024**2,remaining));require(chunk)
                dst.write(chunk);remaining-=len(chunk)
            pos=stop
        dst.flush();require(os.fstat(dst.fileno()).st_size==length)


def inode_stat(raw, kind):
    require(type(raw)is bytes and len(raw)<=65536 and kind in ("directory","regular"))
    line=raw.decode("ascii","strict")
    header=re.search(r"^Inode:\s+[0-9]+\s+Type:\s+(\w+)\s+Mode:\s+[0-7]+\s",line,re.M)
    sizes=re.findall(r"^User:[^\n]*?\bSize:\s+(\d+)\b",line,re.M)
    links=re.findall(r"^Links:\s+(\d+)\b",line,re.M)
    require(header is not None and header[1]==kind and len(sizes)==1 and len(links)==1)
    if kind=="regular":
        require(int(links[0])==1 and 0<int(sizes[0])<=MAX_STATUS)
    return int(sizes[0])


def inspect_status(part, length, env):
    # Read-only debugfs: its default is read-only and -w is never passed.
    def inspect(request):
        return capture(["/usr/sbin/debugfs","-R",request,str(part)],env,debugfs=True)
    stats=inspect("stats").decode("ascii","strict")
    counts=re.findall(r"^Block count:\s+(\d+)\s*$",stats,re.M)
    sizes=re.findall(r"^Block size:\s+(\d+)\s*$",stats,re.M)
    require(len(counts)==len(sizes)==1 and int(sizes[0]) in (1024,2048,4096) and
            0<int(counts[0])*int(sizes[0])<=length)
    for parent in ("/","/var","/var/lib","/var/lib/dpkg"):
        inode_stat(inspect("stat "+parent),"directory")
    path="/var/lib/dpkg/status"
    size=inode_stat(inspect("stat "+path),"regular")
    content=capture(["/usr/sbin/debugfs","-R","cat "+path,str(part)],env,maximum=MAX_STATUS,debugfs=True)
    require(len(content)==size)
    return content


def extract(image, manifest, image_sha, manifest_sha, temporary, *, phase=lambda _:None):
    """Return exact private bytes and hash; caller retains authenticated scope."""
    require(type(image_sha)is str and SHA.fullmatch(image_sha) and type(manifest_sha)is str and SHA.fullmatch(manifest_sha))
    require(digest(image,MAX_IMAGE)[0]==image_sha and digest(manifest,1024**2)[0]==manifest_sha)
    expected=baseline_manifest(manifest.read_bytes())
    require(temporary.resolve()==temporary and temporary.is_dir() and temporary.stat().st_uid==os.geteuid() and
            stat.S_IMODE(temporary.stat().st_mode)==0o700)
    phase("tool_availability")
    for tool in ("/usr/bin/qemu-img","/usr/sbin/sfdisk","/usr/sbin/blkid","/usr/sbin/debugfs"):
        require(os.access(tool,os.X_OK) and Path(tool).is_file())
    with tempfile.TemporaryDirectory(prefix="signed-status-",dir=temporary) as name:
        work=Path(name);env={"PATH":"/usr/bin:/bin:/usr/sbin","LANG":"C","LC_ALL":"C","HOME":str(work),"TMPDIR":str(work)}
        phase("image_geometry")
        info=json.loads(capture(["/usr/bin/qemu-img","info","-f","qcow2","--output=json",str(image)],env))
        size=info.get("virtual-size")
        require(info.get("format")=="qcow2" and not info.get("backing-filename") and
                not info.get("full-backing-filename") and not info.get("format-specific",{}).get("data",{}).get("data-file") and type(size)is int and 0<size<=MAX_RAW and size%SECTOR==0)
        # Sparse conversion is bounded by authenticated virtual size; space
        # exhaustion or unsupported stock tooling holds, never alters the image.
        require(shutil.disk_usage(work).free>=2*size+128*1024**2)
        phase("image_conversion")
        raw=work/"image.raw"
        def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(size,size))
        subprocess.run(["/usr/bin/qemu-img","convert","-f","qcow2","-O","raw","-S","4k",str(image),str(raw)],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=100,env=env,preexec_fn=cap)
        info=raw.lstat();require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size==size and raw.resolve()==raw)
        offset,length,_,_=root_partition(raw,size,env,phase)
        phase("sparse_root")
        part=work/"root.ext4";copy_sparse(raw,part,offset,length)
        phase("root_inode")
        content=inspect_status(part,length,env)
        phase("raw_identity")
        raw_status_identities(content,expected)
        require(digest(image,MAX_IMAGE)[0]==image_sha and digest(manifest,1024**2)[0]==manifest_sha)
        return content,hashlib.sha256(content).hexdigest()
