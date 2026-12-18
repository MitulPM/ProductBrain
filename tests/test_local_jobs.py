from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from engine.python.local_jobs import JobUnavailable, LocalJobs

JOB = "test-job-1"
INPUT = {"case": "Guest comments", "evidence": "fixture#text"}
EFFECT = {"result": "Existing editors retain access"}
CRASH_WORKER = """
from contextlib import closing
import os, sqlite3, sys
from engine.python.local_jobs import LocalJobs
db, crash = sys.argv[1:]
with closing(sqlite3.connect(db, isolation_level=None)) as cx:
    jobs = LocalJobs(cx, now=lambda: 100)
    if crash == 'before-claim':
        os._exit(62)
    lease = jobs.claim('test-job-1', lease_ms=20)
    assert lease is not None
    if crash == 'after-claim':
        os._exit(62)
    jobs.complete(lease, {'result':'Existing editors retain access'},
                  before_commit=(lambda: os._exit(62)) if crash == 'before-commit' else None)
    os._exit(62)
"""


class LocalJobsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.db = Path(self.root.name) / "work.sqlite3"
        self.time = 100
        self.cx = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(self.cx.close)
        self.jobs = LocalJobs(self.cx, now=lambda: self.time)

    def test_fence_prevents_late_commit_and_retry_backs_off(self):
        digest = self.jobs.enqueue(JOB, INPUT)
        self.assertEqual(self.jobs.enqueue(JOB, dict(reversed(list(INPUT.items())))), digest)
        with self.assertRaises(JobUnavailable):
            self.jobs.enqueue(JOB, {})
        expired = self.jobs.claim(JOB, 15)
        self.time = 115
        current = self.jobs.claim(JOB, 20)
        self.assertGreater(current.fence, expired.fence)
        with self.assertRaises(JobUnavailable):
            self.jobs.complete(expired, EFFECT)
        self.jobs.retry(current)
        self.time = 614
        self.assertIsNone(self.jobs.claim(JOB))
        self.time = 615
        self.assertIsNotNone(self.jobs.claim(JOB))

    def test_drain_fences_old_work_and_preserves_exportable_description(self):
        self.jobs.enqueue(JOB, INPUT)
        lease = self.jobs.claim(JOB)
        self.jobs.drain()
        self.assertIsNone(self.jobs.claim(JOB))
        with self.assertRaises(JobUnavailable):
            self.jobs.complete(lease, EFFECT)
        self.assertEqual(self.jobs.export_descriptions()[0]["state"], "cancelled")
        self.assertEqual(self.jobs.export_descriptions()[0]["input"], INPUT)

    def test_process_exit_at_transaction_boundaries(self):
        for point in ("before-claim", "after-claim", "before-commit", "after-commit"):
            with self.subTest(point=point), closing(sqlite3.connect(Path(self.root.name)/point, isolation_level=None)) as cx:
                jobs = LocalJobs(cx, now=lambda: self.time)
                self.time = 100
                digest = jobs.enqueue(JOB, INPUT)
                result = subprocess.run([sys.executable, "-c", CRASH_WORKER, str(Path(self.root.name)/point), point],
                                        check=False, timeout=10)
                self.assertEqual(result.returncode, 62)
                if point != "after-commit":
                    self.time = 150
                    self.assertIsNone(jobs.recover(JOB))
                    active = jobs.claim(JOB)
                    self.assertIsNotNone(active)
                    jobs.complete(active, EFFECT)
                self.assertIsNone(jobs.claim(JOB))
                receipt = jobs.recover(JOB)
                self.assertEqual(jobs.recover(JOB), receipt)
                self.assertEqual(receipt["input_digest"], digest)
                self.assertEqual(receipt["result"], EFFECT)
                self.assertEqual(cx.execute("SELECT count(*) FROM results").fetchone(), (1,))

    def test_rejects_unsupported_store_without_version_change(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as cx:
            cx.execute("CREATE TABLE legacy (id INTEGER)")
            with self.assertRaises(JobUnavailable):
                LocalJobs(cx)
            self.assertEqual(cx.execute("PRAGMA user_version").fetchone(), (0,))
