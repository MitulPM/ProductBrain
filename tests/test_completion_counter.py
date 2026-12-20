"""Dispose of opt-in study data without affecting the fictional product evidence."""
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.completion_counter import (
    CompletionCounter, Diagnostic, ProvenChange, Restatement, Session, install_study_schema,
)

STUDY = "a"*32
OTHER = "b"*32
WORKSPACE = "opaque-workspace-local"
PRODUCT = "scope-firline"
APPROVAL = "0"*64
PROOF = "1"*64
DAY = 86400
SUNDAY = int(datetime(2026,12,20,23,50,tzinfo=UTC).timestamp())
MONDAY = int(datetime(2026,12,21,tzinfo=UTC).timestamp())
BEFORE = "2026-12-14"
AFTER = "2026-12-21"


class CompletionCounterTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "study.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        install_study_schema(self.db)
        with self.db:
            self.db.execute("CREATE TABLE product_evidence (body BLOB NOT NULL)")
            self.db.execute("INSERT INTO product_evidence VALUES (?)",(b"unchanged product receipt",))
        self.owner = object()
        self.agent = object()
        self.ui = object()
        self.outsider = object()
        self.facts = {}
        self.now = SUNDAY
        self.counter = self.make()

    def make(self, enabled=True, db=None):
        def access(current, credential, study):
            self.assertTrue(current.in_transaction)
            if credential is self.outsider:
                return Session(study,"restricted-workspace",True,True)
            if credential not in (self.owner,self.agent,self.ui):
                return None
            return Session(study,WORKSPACE,True,credential is self.owner)

        def resolve(current,session,purpose,handle):
            self.assertTrue(current.in_transaction)
            return self.facts.get((purpose,handle))

        return CompletionCounter(db or self.db,access,resolve,lambda:self.now,enabled=enabled)

    def opt(self, *, zone="UTC", retention_days=30, study=STUDY):
        self.assertEqual(self.counter.opt_in(self.owner,study,zone=zone,retention_days=retention_days),
                         {"state":"opted_in","time_basis":zone})

    def change(self, *, origin="trial", surface="agent", change="invite-rollout", proof=PROOF, timing=None):
        retrieved, executed, proved = timing or (SUNDAY+10,SUNDAY+30,MONDAY)
        return ProvenChange(WORKSPACE,PRODUCT,change,APPROVAL,proof,retrieved,executed,proved,surface,origin,
                            True,True,True,True,("comment","no-paid-seat"),
                            (("comment","pass"),("no-paid-seat","pass")),"pending_not_required")

    def submit(self, fact, *, purpose="completion", token=None, ident="event-a", study=STUDY):
        self.facts[purpose,ident] = fact
        return self.counter.record(token or self.agent,study,purpose,ident)

    def test_default_off_and_missing_or_crossed_consent_do_not_record_zero(self):
        off = self.make(enabled=False)
        self.assertEqual(off.opt_in(self.owner,STUDY,zone="UTC"), {"state":"unavailable"})
        self.assertEqual(self.submit(self.change()), {"state":"not_recording"})
        self.assertEqual(self.counter.weekly(self.owner,STUDY,BEFORE), {"state":"unavailable"})
        self.assertEqual(self.counter.opt_in(self.agent,STUDY,zone="UTC"), {"state":"unavailable"})
        self.opt()
        self.now = MONDAY+100
        self.assertEqual(self.submit(self.change(),token=self.outsider), {"state":"not_recording"})
        self.assertEqual(self.counter.opt_in(self.outsider,STUDY,zone="UTC"), {"state":"unavailable"})
        self.assertEqual(self.counter.weekly(self.outsider,STUDY,AFTER), {"state":"unavailable"})
        self.assertEqual(self.counter.weekly(self.agent,STUDY,AFTER), {"state":"unavailable"})
        self.assertEqual(self.counter.weekly(self.owner,STUDY,AFTER)["as_reported"],0)

    def test_exact_utc_week_uses_last_proof_and_counts_agent_and_ui_once_each(self):
        self.opt()
        self.now = MONDAY+30
        first = self.change()
        second = self.change(surface="ui",change="different-deliverable",proof="2"*64)
        self.assertEqual(self.submit(first), {"state":"recorded"})
        self.assertEqual(self.submit(first,token=self.ui,ident="retry"), {"state":"duplicate"})
        self.assertEqual(self.submit(second,token=self.ui,ident="ui"), {"state":"recorded"})
        self.assertEqual(self.submit(replace(first,change="split-by-reporter"),ident="split"), {"state":"duplicate"})
        self.assertEqual(self.counter.weekly(self.owner,STUDY,BEFORE)["as_reported"],0)
        measure = self.counter.weekly(self.owner,STUDY,AFTER)
        self.assertEqual((measure["as_reported"],measure["corrected"]),(2,2))
        self.now += 8*DAY
        reopened = sqlite3.connect(self.path)
        self.addCleanup(reopened.close)
        recovered = self.make(db=reopened)
        later_retry = replace(first,last_proof_at=self.now-10,approval_digest="3"*64,proof_digest="4"*64)
        self.facts["completion","later"] = later_retry
        self.assertEqual(recovered.record(self.agent,STUDY,"completion","later"),{"state":"duplicate"})
        self.assertEqual(recovered.weekly(self.owner,STUDY,"2026-12-28")["as_reported"],0)
        raw = " ".join(self.db.iterdump())
        for value in (WORKSPACE, PRODUCT, first.change, APPROVAL, PROOF):
            self.assertNotIn(value,raw)

    def test_partial_internal_preconsent_and_mismatched_cannot_qualify(self):
        self.opt()
        self.now = MONDAY+100
        good = self.change()
        variants = (
            replace(good,origin="internal"),replace(good,origin="demo"),
            replace(good,workspace="other-workspace"),replace(good,approved=False),
            replace(good,safeguards_preserved=False),replace(good,complete_coverage=False),
            replace(good,exact_target=False),replace(good,measurement="pending_required"),
            replace(good,outcomes=(("comment","pass"),)),replace(good,outcomes=(("comment","pass"),("no-paid-seat","mismatch"))),
            replace(good,retrieved_at=good.executed_at),replace(good,retrieved_at=SUNDAY-60),
            replace(good,last_proof_at=self.now+1),
        )
        for bad in variants:
            self.assertEqual(self.submit(bad),{"state":"not_qualified"})
        self.assertEqual(self.counter.weekly(self.owner,STUDY,AFTER)["as_reported"],0)

    def test_distinct_purposes_and_return_requires_later_independent_use(self):
        self.opt()
        self.now = MONDAY+100
        for purpose,quality in (("exposure","complete"),("attempt","unverified"),("coverage","partial")):
            fact = Diagnostic(WORKSPACE,"same-id",purpose,MONDAY+20,"agent","trial",quality)
            self.assertEqual(self.submit(fact,purpose=purpose),{"state":"recorded"})
            self.assertEqual(self.submit(fact,purpose=purpose,ident="duplicate"),{"state":"duplicate"})
        returning = Diagnostic(WORKSPACE,"return-a","return",MONDAY+30,"agent","trial","complete",
                               prior_session_at=SUNDAY+10,independent_return=True)
        self.assertEqual(self.submit(replace(returning,prior_session_at=MONDAY+10),purpose="return"),
                         {"state":"not_qualified"})
        self.assertEqual(self.submit(replace(returning,independent_return=False),purpose="return"),
                         {"state":"not_qualified"})
        self.assertEqual(self.submit(returning,purpose="return"),{"state":"recorded"})
        report = self.counter.weekly(self.owner,STUDY,AFTER)
        self.assertEqual(report["as_reported"],0)
        self.assertEqual([report["diagnostics"][purpose][quality] for purpose,quality in
                          (("exposure","complete"),("attempt","unverified"),("coverage","partial"),("return","complete"))],
                         [1,1,1,1])

    def test_week_zone_is_explicit_and_historical_restatement_keeps_original_count(self):
        self.opt(zone="Asia/Kolkata")
        self.now = MONDAY+60
        eastern_week = self.change(timing=(SUNDAY+10,SUNDAY+30,SUNDAY+60))
        self.assertEqual(self.submit(eastern_week),{"state":"recorded"})
        report = self.counter.weekly(self.owner,STUDY,AFTER)
        self.assertEqual((report["as_reported"],report["time_basis"]),(1,"Asia/Kolkata"))
        self.assertEqual(self.counter.weekly(self.owner,STUDY,BEFORE),{"state":"unavailable"})
        self.now += 8*DAY
        correction = Restatement(WORKSPACE,PRODUCT,eastern_week.change,PROOF,"5"*64,"conflicting")
        wrong = replace(correction,original_proof="6"*64)
        self.assertEqual(self.submit(wrong,purpose="restatement"),{"state":"not_qualified"})
        self.assertEqual(self.submit(correction,purpose="restatement"),{"state":"recorded"})
        self.assertEqual(self.submit(correction,purpose="restatement"),{"state":"duplicate"})
        corrected = self.counter.weekly(self.owner,STUDY,AFTER)
        self.assertEqual((corrected["as_reported"],corrected["corrected"],corrected["restated_changes"]),(1,0,1))

    def test_opt_out_and_retention_purge_only_the_selected_study(self):
        self.opt(retention_days=1)
        self.opt(study=OTHER)
        self.now = MONDAY+100
        self.assertEqual(self.submit(self.change()),{"state":"recorded"})
        self.assertEqual(self.submit(self.change(),study=OTHER),{"state":"recorded"})
        self.assertEqual(self.counter.expire(self.owner,STUDY),{"state":"not_expired"})
        self.assertEqual(self.counter.opt_out(self.owner,OTHER),{"state":"opted_out"})
        self.assertEqual(self.submit(self.change(),study=OTHER),{"state":"not_recording"})
        self.assertFalse(self.counter.weekly(self.owner,OTHER,AFTER)["counting_active"])
        self.now=SUNDAY+DAY
        self.assertEqual(self.counter.weekly(self.owner,STUDY,AFTER),{"state":"unavailable"})
        self.assertEqual(self.counter.expire(self.owner,STUDY),{"state":"purged"})
        self.assertEqual(self.db.execute("SELECT count(*) FROM completion_changes_v1").fetchone(),(1,))
        self.assertEqual(self.counter.purge(self.agent,OTHER),{"state":"unavailable"})
        self.assertEqual(self.counter.purge(self.owner,OTHER),{"state":"purged"})
        self.assertEqual(self.db.execute("SELECT body FROM product_evidence").fetchone(),(b"unchanged product receipt",))


if __name__ == "__main__":
    unittest.main()
