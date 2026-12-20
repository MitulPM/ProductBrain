from contextlib import closing
from dataclasses import replace
import sqlite3
import unittest

from engine.python.agent_reply import Binding, Replies, ReplyUnavailable, Session
from engine.python.local_jobs import LocalJobs

BASE = Binding("workspace-1", "product-1", 2, "a"*64, "agent-a", ("case-b", "case-a"))
PERMITTED = Session("workspace-1", "product-1", "agent-a",
                    frozenset({"submit-evidence","read-history","read-request"}), frozenset(BASE.cases), 2000)
ID = "work-pilot"

def wire(lease):
    return {"work": ID, "claim": lease.fence, "packet": BASE.packet,
            "observations": [{"case": "case-a", "observation": "Check renewal timing."}]}


class AgentReplyTests(unittest.TestCase):
    def test_recovery_old_lease_and_duplicate_do_not_write_again(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            clock = [1000]
            jobs = LocalJobs(db, lambda: clock[0])
            current = [BASE]
            gateway = Replies(jobs, lambda _: current[0])
            gateway.open(ID, BASE)
            first = jobs.claim(ID, 10)
            with self.assertRaises(RuntimeError):
                gateway.submit(PERMITTED, BASE, first, wire(first),
                               before_commit=lambda: (_ for _ in ()).throw(RuntimeError("interrupted")))
            self.assertIsNone(jobs.recover(ID))
            clock[0] += 10
            second = jobs.claim(ID, 10)
            with self.assertRaises(ReplyUnavailable):
                gateway.submit(PERMITTED, BASE, first, wire(first))
            good = gateway.submit(PERMITTED, BASE, second, wire(second))
            self.assertEqual(gateway.submit(PERMITTED, BASE, second, wire(second)),
                             {"state":"already-recorded","receipt":good["receipt"]})
            self.assertEqual(db.execute("SELECT count(*) FROM results").fetchone()[0], 1)
            current[0] = replace(BASE, revision=3)
            with self.assertRaises(ReplyUnavailable):
                gateway.submit(PERMITTED, BASE, second, wire(second))
            self.assertEqual(gateway.history(PERMITTED, BASE, ID)["state"], "historical-evidence")
            with self.assertRaises(ReplyUnavailable):
                gateway.history(replace(PERMITTED, effects=frozenset()), BASE, ID)
            with self.assertRaises(ReplyUnavailable):
                gateway.history(replace(PERMITTED, cases=frozenset({"case-a"})), BASE, ID)

    def test_wrong_selection_restore_and_disable_are_non_mutating(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            jobs = LocalJobs(db, lambda: 1000)
            gateway = Replies(jobs, lambda _: BASE)
            gateway.open(ID, BASE)
            lease = jobs.claim(ID, 10)
            for bad in (wire(lease)|{"observations":[{"case":"unrelated","observation":"private"}]},
                        wire(lease)|{"approval":True}, wire(lease)|{"packet":"f"*64}):
                with self.assertRaises(ReplyUnavailable):
                    gateway.submit(PERMITTED, BASE, lease, bad)
            with self.assertRaises(ReplyUnavailable):
                gateway.submit(replace(PERMITTED, workspace="restored-workspace"), BASE, lease, wire(lease))
            stopped = Replies(jobs, lambda _: BASE, intake=False)
            with self.assertRaises(ReplyUnavailable):
                stopped.submit(PERMITTED, BASE, lease, wire(lease))
            self.assertEqual(stopped.request(PERMITTED, BASE, ID)["binding"], BASE.describe())
            self.assertIsNone(jobs.recover(ID))
