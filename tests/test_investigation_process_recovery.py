"""Real child loss against a disposable database; no approval or external effect."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from engine.python.local_jobs import JobUnavailable, LocalJobs


_CHILD = r"""
import os,sqlite3,sys
from engine.python.local_jobs import LocalJobs
db=sqlite3.connect(sys.argv[1],isolation_level=None)
jobs=LocalJobs(db,lambda:100)
lease=jobs.claim("repair-fixture",10)
if lease is None: raise SystemExit(98)
if sys.argv[2]=="before-commit":
    jobs.complete(lease,{"proof":"audit-v13","policy_changed":False},before_commit=lambda:os._exit(23))
else:
    jobs.complete(lease,{"proof":"audit-v13","policy_changed":False})
    os._exit(23)
raise SystemExit(99)
"""


class InvestigationProcessRecovery(unittest.TestCase):
    def crash(self,path,phase):
        child = subprocess.run([sys.executable,"-c",_CHILD,str(path),phase], capture_output=True, timeout=10)
        self.assertEqual((child.returncode,child.stdout,child.stderr),(23,b"",b""))

    def test_before_commit_crash_keeps_no_result_and_resume_writes_one(self):
        with tempfile.TemporaryDirectory() as temp:
            file=Path(temp)/"disposable.sqlite"
            with closing(sqlite3.connect(file,isolation_level=None)) as db:
                jobs=LocalJobs(db,lambda:100)
                jobs.enqueue("repair-fixture",{"case":"guest","prior":"audit-v12"})
            self.crash(file,"before-commit")
            with closing(sqlite3.connect(file,isolation_level=None)) as db:
                jobs=LocalJobs(db,lambda:109)
                self.assertIsNone(jobs.recover("repair-fixture"))
                self.assertIsNone(jobs.claim("repair-fixture",10))
            with closing(sqlite3.connect(file,isolation_level=None)) as db:
                jobs=LocalJobs(db,lambda:110)
                lease=jobs.claim("repair-fixture",10)
                self.assertIsNotNone(lease)
                result={"proof":"audit-v13","policy_changed":False}
                first=jobs.complete(lease,result)
                for _ in range(2):
                    with self.assertRaises(JobUnavailable):
                        jobs.complete(lease,result)
                self.assertEqual(jobs.recover("repair-fixture")["receipt"],first)
                self.assertEqual(jobs.recover("repair-fixture")["result"],result)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))

    def test_after_commit_reply_loss_looks_up_same_result_never_resends(self):
        with tempfile.TemporaryDirectory() as temp:
            file=Path(temp)/"disposable.sqlite"
            with closing(sqlite3.connect(file,isolation_level=None)) as db:
                LocalJobs(db,lambda:100).enqueue("repair-fixture",{"case":"guest","prior":"audit-v12"})
            self.crash(file,"after-commit")
            with closing(sqlite3.connect(file,isolation_level=None)) as db:
                jobs=LocalJobs(db,lambda:120)
                first=jobs.recover("repair-fixture")
                self.assertEqual(first["result"],{"proof":"audit-v13","policy_changed":False})
                for _ in range(2):
                    self.assertEqual(jobs.recover("repair-fixture"),first)
                    self.assertIsNone(jobs.claim("repair-fixture",10))
                self.assertEqual(db.execute("SELECT count(*) FROM results").fetchone(),(1,))
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))
