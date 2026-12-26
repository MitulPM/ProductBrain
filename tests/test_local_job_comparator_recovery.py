"""Explicit-only experiment guard; never imports or executes DBOS."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from engine.python.local_jobs import LocalJobs

COMPARATOR=Path(__file__).resolve().parents[1]/"experiments"/"compare_local_jobs.py"


class ComparativeRecoveryGuardTests(unittest.TestCase):
    def test_explicit_resume_refuses_lost_or_conflicting_work_without_creating_it(self):
        with tempfile.TemporaryDirectory(prefix="pb-job-guard-") as temporary:
            root=Path(temporary)
            env={"PATH":"/usr/bin:/bin","HOME":temporary,"PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1"}
            def resume():
                return subprocess.run([sys.executable,str(COMPARATOR),"explicit",temporary,"resume"],
                                      env=env,capture_output=True,text=True,timeout=8).returncode
            self.assertNotEqual(resume(),0)
            path=root/"jobs.sqlite3"
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path,isolation_level=None)) as cx:
                LocalJobs(cx,now=lambda:100)
            original=sha256(path.read_bytes()).hexdigest()
            self.assertNotEqual(resume(),0)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(),original)
            with closing(sqlite3.connect(path,isolation_level=None)) as cx:
                LocalJobs(cx,now=lambda:100).enqueue("fixture-guest-comment",{"case":"Different case"})
            original=sha256(path.read_bytes()).hexdigest()
            self.assertNotEqual(resume(),0)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(),original)
