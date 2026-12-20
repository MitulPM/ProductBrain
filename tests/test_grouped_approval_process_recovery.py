"""Crash only a disposable PRB-054 approval transaction, never an owner workflow."""
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

import test_grouped_approval as fixture

_CHILD = r"""
import os, sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0, sys.argv[1])
from test_grouped_approval import GroupedApprovalTests, AUTHORITY, BINDING, ROOTS, SELECT

sample = GroupedApprovalTests()
sample.path = Path(sys.argv[2])
with closing(sample.connection()) as db:
    app = sample.app(db)
    attempt = sample.attempt(app.preview(AUTHORITY, BINDING, ROOTS))
    seen_revision = False
    def checkpoint(sql):
        global seen_revision
        sql = sql.strip().upper()
        if sql.startswith("INSERT INTO GROUPED_REVIEW_REVISIONS_V1"):
            seen_revision = True
        if sql.startswith("INSERT INTO GROUPED_REVIEW_RECEIPTS_V1") and seen_revision:
            os._exit(23)
    if sys.argv[3] == 'pre-receipt':
        db.set_trace_callback(checkpoint)
    recorded = app.confirm(AUTHORITY, BINDING, ROOTS, SELECT, attempt)
    if recorded['state'] != 'recorded_group' or db.in_transaction:
        raise SystemExit(90)
    os._exit(24)
"""


class GroupedApprovalProcessRecovery(unittest.TestCase):
    def run_case(self, phase):
        fake = fixture.GroupedApprovalTests()
        self.addCleanup(fake.doCleanups)
        fake.setUp()
        preview = fake.app().preview(fixture.AUTHORITY, fixture.BINDING, fixture.ROOTS)
        attempt = fake.attempt(preview)
        args = (sys.executable, "-B", "-c", _CHILD, str(Path(__file__).resolve().parent), str(fake.path), phase)
        stopped = subprocess.run(args, capture_output=True, timeout=10)
        self.assertEqual((stopped.returncode, stopped.stdout, stopped.stderr),
                         (23 if phase == "pre-receipt" else 24, b"", b""))
        with closing(fake.connection()) as connection:
            recovery = fake.app(connection, enabled=False)
            first = recovery.lookup_receipt(fixture.AUTHORITY, attempt)
            self.assertEqual(recovery.lookup_receipt(fixture.AUTHORITY, attempt), first)
            self.assertEqual(recovery.confirm(fixture.AUTHORITY, fixture.BINDING, fixture.ROOTS,
                                                fixture.SELECT, attempt), {"state":"unavailable"})
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            return first, fake.counts(), attempt

    def test_exit_mid_commit_rolls_back_local_approval_and_receipt(self):
        first, counts, attempt = self.run_case("pre-receipt")
        self.assertEqual(first, {"state": "unavailable"})
        self.assertEqual(counts, (0, 0))

    def test_exit_after_commit_is_exact_lookup_not_resubmit(self):
        first, counts, attempt = self.run_case("reply-lost")
        self.assertEqual(first["state"], "recorded_group")
        self.assertEqual(first["receipt"]["attempt"], asdict(attempt))
        self.assertEqual(counts, (1, 1))
