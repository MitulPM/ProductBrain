"""Disposable candidate comparison, including cold, consistent SQLite restore.

Run in an independently reviewed credential-free, network-disabled environment.
DBOS is pinned for the comparative arm only; no ProductBrain runtime dependency.
The original two-candidate crash fixture is reused without changing it.
"""
from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from compare_local_jobs import PHASES, EXIT, IDENT, INPUT, RESULT, _body, __file__ as COMPARATOR


def elapsed(start):
    return round((perf_counter_ns()-start)/1e6,3)


def run(mode, root, phase, home):
    start=perf_counter_ns()
    child=subprocess.run([sys.executable,COMPARATOR,mode,str(root),phase],
            env={"PATH":"/usr/bin:/bin","HOME":str(home),"PYTHONUNBUFFERED":"1",
                 "PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1"},
            text=True,capture_output=True,timeout=30,cwd=root)
    expected=0 if phase=="resume" else EXIT
    if child.returncode!=expected:
        raise RuntimeError(f"{mode}/{phase}: exit {child.returncode}")
    result=None
    if expected==0:
        lines=[line for line in child.stdout.splitlines() if line.startswith("FIXTURE:")]
        assert len(lines)==1
        result=json.loads(lines[0].removeprefix("FIXTURE:"))
    return result,elapsed(start)


def source_hashes(root):
    # The child has exited; no writer exists in this private scenario.
    # SQLite may maintain shared-memory lock metadata during snapshot.
    return {p.name:sha256(p.read_bytes()).hexdigest() for p in root.iterdir()
            if p.name.endswith((".sqlite3","-wal","-journal")) and p.is_file()}


def snapshot(source,target):
    target.mkdir(mode=0o700)
    before=source_hashes(source)
    start=perf_counter_ns()
    for original in sorted(source.glob("*.sqlite3")):
        assert original.is_file() and not original.is_symlink()
        with closing(sqlite3.connect(original.as_uri()+"?mode=ro",uri=True)) as live, closing(sqlite3.connect(target/original.name)) as sealed:
            live.backup(sealed)
            assert sealed.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
    timing=elapsed(start)
    assert source_hashes(source)==before, "Cold source changed during snapshot."
    return timing,sum(p.stat().st_size for p in target.glob("*.sqlite3"))


def expected_result():
    digest=sha256(_body(INPUT).encode("ascii")).hexdigest()
    receipt=sha256((IDENT+":"+digest+":"+_body(RESULT)).encode("ascii")).hexdigest()
    return {"job":IDENT,"input_digest":digest,"result":RESULT,"receipt":receipt}


def read_state(mode,directory,phase,*,resumed=False):
    """Assert the *already existing* durable work and exact effect journal."""
    expected=expected_result()
    paths={p.name for p in directory.glob("*.sqlite3")}
    if mode=="explicit":
        assert paths=={"jobs.sqlite3"}, "Missing or unexpected explicit database."
        with closing(sqlite3.connect((directory/"jobs.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            state="done" if resumed or phase=="after-commit" else ("pending" if phase=="before-claim" else "leased")
            fence=(1 if phase in ("before-claim","after-commit") else 2) if resumed else (0 if phase=="before-claim" else 1)
            expires=120 if state=="leased" else None
            assert db.execute("SELECT id,body,digest,state,fence,expires FROM jobs").fetchall()==[
                (IDENT,_body(INPUT),expected["input_digest"],state,fence,expires)]
            effects=db.execute("SELECT job,input_digest,result,receipt FROM results").fetchall()
        attempts=None
    else:
        assert paths=={"workflow.sqlite3","effects.sqlite3"}, "Missing or unexpected DBOS database."
        # DBOS 3.8.0 exact public schema, checked independently of the
        # application effect. A missing workflow must never count as recovery.
        state="SUCCESS" if resumed else "PENDING"
        with closing(sqlite3.connect((directory/"workflow.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            assert db.execute("SELECT workflow_uuid,status,application_version FROM workflow_status").fetchall()==[
                (IDENT,state,"fixture-v1")]
        with closing(sqlite3.connect((directory/"effects.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
            effects=db.execute("SELECT job,input_digest,result,receipt FROM effects").fetchall()
            attempts=db.execute("SELECT job FROM attempts").fetchall()
            assert all(row==(IDENT,) for row in attempts)
            attempts=len(attempts)
        # After the deliberate crash before acknowledgement, re-executing the
        # idempotent local step is expected; never count it as another effect.
        if resumed:
            minimum=2 if phase=="after-commit" else 1
            assert attempts>=minimum
        else:
            assert attempts==(1 if phase=="after-commit" else 0)
    wanted=[(IDENT,expected["input_digest"],_body(RESULT),expected["receipt"])] if resumed or phase=="after-commit" else []
    assert effects==wanted, "The exact local effect/receipt row differs."
    return {"state":state,"effect_count":len(effects),"committed_effect_attempts":attempts}


def compare(*,explicit_only=False):
    modes=("explicit",) if explicit_only else ("explicit","dbos")
    if not explicit_only and version("dbos")!="3.8.0":
        raise RuntimeError("Exact DBOS 3.8.0 required.")
    records=[]
    with tempfile.TemporaryDirectory(prefix="pb-job-restore-") as tmp:
        parent=Path(tmp);home=parent/"home";home.mkdir(mode=0o700)
        for phase in PHASES:
            receipts=[]
            for mode in modes:
                original=parent/(phase+"-"+mode);original.mkdir(mode=0o700)
                backup=parent/(original.name+"-backup")
                restored=parent/(original.name+"-restored")
                _,crash_ms=run(mode,original,phase,home)
                before=source_hashes(original)
                crash_state=read_state(mode,original,phase)
                assert source_hashes(original)==before
                # Both candidates' required stores are frozen by actual
                # child exit before snapshot; no independent live multi-DB promise.
                backup_ms,backup_bytes=snapshot(original,backup)
                restore_ms,restore_bytes=snapshot(backup,restored)
                assert backup_bytes==restore_bytes
                assert read_state(mode,backup,phase)==read_state(mode,restored,phase)==crash_state
                observed=[]
                for directory in (original,restored):
                    first,t1=run(mode,directory,"resume",home)
                    first_state=read_state(mode,directory,phase,resumed=True)
                    second,t2=run(mode,directory,"resume",home)
                    second_state=read_state(mode,directory,phase,resumed=True)
                    assert first==second==expected_result()
                    assert first_state==second_state, "Second recovery changed the effect journal."
                    observed.append((first,t1,t2,second_state))
                assert observed[0][0]==observed[1][0]
                receipts.append(observed[0][0]["receipt"])
                records.append({"mode":mode,"phase":phase,"crash_ms":crash_ms,
                    "crash_state":crash_state,"backup_ms":backup_ms,"restore_ms":restore_ms,"backup_bytes":backup_bytes,
                    "live_resume_ms":[observed[0][1],observed[0][2]],"restored_resume_ms":[observed[1][1],observed[1][2]],
                    "live_effect_attempts":observed[0][3]["committed_effect_attempts"],
                    "restored_effect_attempts":observed[1][3]["committed_effect_attempts"],
                    "receipt":observed[0][0]["receipt"],"same_receipt":True,"one_effect":True})
            assert len(set(receipts))==1
    return {"synthetic":True,"comparative":not explicit_only,"dbos_version":None if explicit_only else "3.8.0",
            "python":sys.version.split()[0],"sqlite":sqlite3.sqlite_version,"records":records,
            "limits":["Cold process exit only, no physical suspend or network provider.",
                      "Logical SQLite copy after all writers exit; no live two-store snapshot claim.",
                      "Local process setup and restore latency, not throughput.",
                      "DBOS before-claim means durable workflow start before application effect-step dispatch, not an internal DBOS lease.",
                      "No production dependency or DBOS execution implied by the explicit-only arm."]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--explicit-only",action="store_true")
    print(json.dumps(compare(explicit_only=parser.parse_args().explicit_only),indent=2))
