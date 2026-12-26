"""Disposable, exact ordinary export -> preceding installed draft adapter proof."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory

DRAFT="drafts-v1.sqlite3"
PORTABLE="ProductBrain-unsaved-draft.json"
MANIFEST="adapter-revert-proof.json"
FOLDER="draft-adapter-revert-proof"
HEX=re.compile(r"[a-f0-9]{64}\Z")
FILES={DRAFT,PORTABLE,MANIFEST}


def digest(raw):
    return sha256(raw).hexdigest()


def sealed(path,limit):
    def stamp(value):
        return (value.st_dev,value.st_ino,value.st_size,value.st_mode,value.st_uid,value.st_nlink,value.st_mtime_ns,value.st_ctime_ns)
    info=path.lstat()
    assert path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode)
    assert info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1
    assert 0<info.st_size<=limit
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        assert stamp(os.fstat(stream.fileno()))==stamp(info)
        raw=stream.read(limit+1)
        assert stamp(os.fstat(stream.fileno()))==stamp(info)
    assert len(raw)==info.st_size and stamp(path.lstat())==stamp(info)
    return raw


def private_write(path,raw):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())


def stage(home,draft,portable,before,candidate_sha):
    # Called only by the actual native denial/export witness, not a user
    # pathname or a production action. Copy only the exact committed draft
    # journal and actual exported file (no evidence, authority or grants).
    home=Path(home)
    assert home.resolve(strict=True)==home and home.stat().st_uid==os.geteuid()
    assert HEX.fullmatch(candidate_sha) and 100<=len(draft)<=16*1024*1024
    assert draft[:16]==b"SQLite format 3\0" and draft[18:20]==b"\x01\x01"
    assert 0<len(portable)<=512*1024
    exported=json.loads(portable)
    assert exported.keys()=={"format","based_on_revision","body"}
    assert exported["format"]=="productbrain-draft-copy-v1" and exported["based_on_revision"]==before["revision"]
    assert exported["body"]!=before["body"]
    assert exported["body"]["active_case"]==before["body"]["active_case"]
    assert {row["id"] for row in exported["body"]["cases"]}=={row["id"] for row in before["body"]["cases"]}
    folder=home/FOLDER;folder.mkdir(mode=0o700)
    private_write(folder/DRAFT,draft)
    private_write(folder/PORTABLE,portable)
    manifest={"format":"ordinary-draft-adapter-revert-v1","draft_sha256":digest(draft),"portable_sha256":digest(portable),
              "candidate_engine_sha256":candidate_sha,"before":before}
    private_write(folder/MANIFEST,json.dumps(manifest,ensure_ascii=True,separators=(",",":")).encode("ascii"))
    return folder


def read_proof(folder):
    folder=Path(folder)
    info=folder.lstat()
    assert folder.resolve(strict=True)==folder and stat.S_ISDIR(info.st_mode)
    assert info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700
    assert set(p.name for p in folder.iterdir())==FILES
    raw=sealed(folder/DRAFT,16*1024*1024)
    portable=sealed(folder/PORTABLE,512*1024)
    manifest=sealed(folder/MANIFEST,512*1024)
    record=json.loads(manifest)
    assert set(record)=={"format","draft_sha256","portable_sha256","candidate_engine_sha256","before"}
    assert record["format"]=="ordinary-draft-adapter-revert-v1" and HEX.fullmatch(record["candidate_engine_sha256"])
    assert (digest(raw),digest(portable))==(record["draft_sha256"],record["portable_sha256"])
    copied=json.loads(portable)
    assert copied.keys()=={"format","based_on_revision","body"} and copied["format"]=="productbrain-draft-copy-v1"
    before=record["before"]
    assert set(before)=={"product","draft","revision","receipt","body"} and copied["based_on_revision"]==before["revision"] and copied["body"]!=before["body"]
    return raw,portable,manifest,before,copied["body"],record["candidate_engine_sha256"]


def rows(path):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("PRAGMA user_version").fetchone()==(1,)
        assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
        return db.execute("SELECT product,draft,revision,receipt,body FROM draft_revisions ORDER BY product,draft,revision").fetchall()


def verify_reverted_adapter(folder,parent,engine,owner):
    # Exact installed preceding adapter, not an alternate simulated engine.
    # Tests can independently qualify the deterministic copy boundary; the
    # hosted caller below supplies the actual old packaged engine and owner.
    raw,portable,manifest,before,edited,candidate_sha=read_proof(folder)
    with engine.open("rb") as stream:
        from hashlib import file_digest
        assert file_digest(stream,"sha256").hexdigest()!=candidate_sha, "Adapter did not change."
    with TemporaryDirectory(prefix="pbr-",dir=parent) as private:
        root=Path(private).resolve(strict=True)
        workspace=root/"workspace";runtime=root/"run"
        workspace.mkdir(mode=0o700);runtime.mkdir(mode=0o700)
        assert len(os.fsencode(runtime/("0"*32+".sock")))<=107
        target=workspace/DRAFT;private_write(target,raw)
        earlier=rows(target)
        assert earlier and all(row[:2]==(before["product"],before["draft"]) for row in earlier)
        assert earlier[-1][2:4]==(before["revision"],before["receipt"]) and json.loads(earlier[-1][4])==before["body"]
        # Ordinary authenticated prior adapter reads the same revision. The
        # later mode is not implemented in this genuinely earlier adapter.
        with owner(workspace,runtime) as send:
            assert send("read_draft",None)=={"state":"draft","record":before}
            assert send("read_draft",{"mode":"latest_saved","product":before["product"],"draft":before["draft"]})=={"state":"invalid"}
            assert target.read_bytes()==raw and rows(target)==earlier
            assert sealed(folder/PORTABLE,512*1024)==portable
            # Explicit recovery into only the separate disposable clone,
            # after observing the unsaved buffer was not silently committed.
            saved=send("save_draft",{"revision":before["revision"],"body":edited})
            assert saved.get("state")=="saved" and saved["product"]==before["product"] and saved["draft"]==before["draft"]
            assert saved["revision"]==before["revision"]+1 and saved["receipt"]!=before["receipt"]
        with owner(workspace,runtime) as send:
            assert send("read_draft",None)=={"state":"draft","record":{**before,"revision":saved["revision"],"receipt":saved["receipt"],"body":edited}}
        observed=rows(target)
        assert observed[:-1]==earlier and len(observed)==len(earlier)+1
        assert observed[-1][:4]==(before["product"],before["draft"],saved["revision"],saved["receipt"])
        assert json.loads(observed[-1][4])==edited
        assert set(p.name for p in workspace.glob("*.sqlite3"))=={DRAFT}
        assert not (workspace/".productbrain.owner.json").exists()
    assert read_proof(folder)==(raw,portable,manifest,before,edited,candidate_sha)


def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.geteuid()!=0
    folder,parent,engine=(Path(value).resolve(strict=True) for value in sys.argv[1:])
    temp=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert folder==temp/"PB ordinary GUI"/"home"/FOLDER and parent==temp/"prb013-install"
    assert engine.name=="productbrain-engine" and engine.is_relative_to(Path("/usr/lib")) and engine.is_file()
    repo=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(repo));sys.path.insert(0,str(repo/"tests"))
    from test_approval_owner_ipc import owner
    os.environ["PB_APPROVAL_PACKAGED_ENGINE"]=str(engine)
    verify_reverted_adapter(folder,parent,engine,owner)
    # Exact synthetic transfer is no longer needed. Remove only its known
    # private inventory; no retained user workspace or evidence is selected.
    for name in FILES:
        (folder/name).unlink()
    folder.rmdir()
    print("PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS",flush=True)


if __name__=="__main__":
    main()
