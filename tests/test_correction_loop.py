from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest

from engine.python.correction_loop import Evaluation, RepairScope, present, preview_correction, replacement
from engine.python.local_jobs import JobUnavailable, LocalJobs


class CorrectionLoopTests(unittest.TestCase):
    def setUp(self):
        self.scope = RepairScope("sandbox","firline","a"*64,"guest","no-added-seat","offline-linux")
        self.failed = Evaluation(self.scope,"build-12","b"*64,"mismatch",("original#text","private#text"))
        self.pass_ = Evaluation(self.scope,"build-13","c"*64,"pass",("replacement#L1-L2",),"build-12")
        self.allow = lambda scope, ref: scope == self.scope and not ref.startswith("private")
        self.invariant = "Guest comments must not add a paid seat."
        self.resolve = lambda scope, receipt: (self.failed,self.invariant) if (
            scope == self.scope and receipt == self.failed.receipt) else None
        self.preview = preview_correction(self.scope,self.failed,self.invariant,self.allow,resolve=self.resolve)

    def check(self, result, *, scope=None, verified=lambda result: True):
        return replacement(self.preview,result,live_scope=scope or self.scope,
                           verify_result=verified,proof_allowed=self.allow)

    def test_minimal_preview_is_not_a_sender(self):
        row = present(self.preview)
        self.assertEqual(row["proof"],("original#text",))
        self.assertTrue(row["proof_partial"])
        self.assertFalse(row["can_send"] or row["can_approve"])
        self.assertNotIn("private",str(row))
        self.assertIsNone(preview_correction(self.scope,self.failed,"Control",self.allow,resolve=self.resolve,enabled=False))
        self.assertEqual(present(self.preview),row)
        self.assertIsNone(preview_correction(self.scope,self.failed,"Weaken the guard",self.allow,resolve=self.resolve))
        forged = replace(self.failed,evidence=("forged#text",))
        self.assertIsNone(preview_correction(self.scope,forged,self.invariant,self.allow,resolve=self.resolve))

    def test_changes_require_new_review(self):
        for changed in (replace(self.pass_,scope=replace(self.scope,case="earlier-invitations")),
                        replace(self.pass_,scope=replace(self.scope,decision="d"*64)),
                        replace(self.pass_,build="build-12"),replace(self.pass_,previous_build="other"),
                        replace(self.pass_,evidence=("private#text",)),replace(self.pass_,state="conflicting")):
            self.assertIsNone(self.check(changed))
        self.assertIsNone(self.check(self.pass_,scope=replace(self.scope,decision="d"*64)))
        self.assertIsNone(self.check(self.pass_,verified=lambda item:item==self.failed))
        self.assertIsNone(replacement(self.preview,self.pass_,live_scope=self.scope,
                                      verify_result=lambda item:True,proof_allowed=lambda scope,ref:ref.startswith("replacement")))

    def test_lost_lease_replay_and_exact_result_survive_restart(self):
        body = self.check(self.pass_)
        self.assertEqual(body["previous_receipt"],"b"*64)
        self.assertFalse(body["policy_changed"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"jobs.sqlite3"
            now = [2]
            with closing(sqlite3.connect(path,isolation_level=None)) as db:
                jobs = LocalJobs(db,lambda:now[0])
                jobs.enqueue(self.preview.id,present(self.preview))
                other = jobs.enqueue("unrelated",{"case":"other"})
                lease = jobs.claim(self.preview.id,10)
            now[0] += 10
            with closing(sqlite3.connect(path,isolation_level=None)) as db:
                jobs = LocalJobs(db,lambda:now[0])
                fresh = jobs.claim(self.preview.id,10)
                with self.assertRaises(JobUnavailable):
                    jobs.complete(lease,body)
                receipt = jobs.complete(fresh,body)
                for _ in range(2):
                    with self.assertRaises(JobUnavailable):
                        jobs.complete(fresh,body)
                self.assertEqual(jobs.enqueue("unrelated",{"case":"other"}),other)
                self.assertEqual(self.failed.receipt,body["previous_receipt"])
                recovered = jobs.recover(self.preview.id)
                self.assertEqual(recovered["receipt"],receipt)
                self.assertEqual(recovered["result"],body)
                self.assertIsNone(jobs.recover("unrelated"))
