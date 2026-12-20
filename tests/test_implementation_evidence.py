"""Fixture build observations only. No CI, logs, customer records, or approvals."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.implementation_evidence import (
    Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, SourceFacts, Target,
    install_evidence_schema,
)

DECISION = sha256(b"fixture-accepted-decision").hexdigest()
B12 = Target("fixture-workspace","firline",DECISION,"guest-comment","build-12","linux-qa")
B13 = replace(B12, build="build-13")
STAGE13 = replace(B13, environment="staging")


def artifact(key, raw=None, *, binary=False):
    return Artifact(key + ("#artifact" if binary else "#text"), sha256(raw or key.encode()).hexdigest(),
                    None if binary else 1, None if binary else 1)


def evidence(target, assertion, source, origin, *, modality, producer="fixture-runner", method="review-record"):
    return SourceFacts(target,assertion,source,origin,producer,method,modality)


class ImplementationEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db_path = Path(temp.name) / "observations.sqlite"
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        install_evidence_schema(self.db)
        self.machine = object()
        self.manual = object()
        self.agent = object()
        self.sources = {}
        self.revoked = set()
        self.attested = set()
        self.now = 300
        self.store = self.open()

    def open(self, db=None, enabled=True):
        def auth(current, credential, target):
            self.assertTrue(current.in_transaction)
            if (target not in (B12,B13,STAGE13) or target in self.revoked
                    or credential not in (self.machine,self.manual,self.agent)):
                return None
            kind, principal = {
                self.machine: ("machine_checked","independent-verifier"),
                self.manual: ("manual","fixture-owner"),
                self.agent: ("agent_reported","fixture-agent"),
            }[credential]
            return Collector(target, principal, kind, True, True)

        def assertion(current,target,identity):
            self.assertTrue(current.in_transaction)
            spec = {"seats":("seats",int),"comments":("boolean",bool),"note":("text",str)}.get(identity)
            return CatalogAssertion(target,identity,100 if target==B12 else 200,*spec) if spec else None

        def read_source(current,collector,loc):
            self.assertTrue(current.in_transaction)
            return self.sources.get(loc.reference)

        def proof(current,collector,obs,metadata):
            self.assertTrue(current.in_transaction)
            return (collector.principal, obs, metadata) in self.attested

        return ImplementationEvidence(db or self.db,auth,assertion,read_source,proof,lambda:self.now,enabled=enabled)

    def source(self, target, assertion, key, modality, *, origin=None, method="review-record", producer="fixture-runner",
               raw=None, binary=False):
        ref = artifact(key,raw,binary=binary)
        self.sources[ref.reference] = evidence(target,assertion,ref,origin or key,modality=modality,
                                               method=method,producer=producer)
        return ref

    def allow_machine(self, obs):
        self.attested.add(("independent-verifier",obs,self.sources[obs.source.reference]))

    def test_golden_builds_store_exact_seat_and_comment_observations_without_merging_environments(self):
        ref12 = self.source(B12,"seats","b12-seat-record","seat-record")
        image12 = self.source(B12,"comments","b12-shot","screenshot",binary=True)
        ref13 = self.source(B13,"seats","b13-seat-record","seat-record")
        stage = self.source(STAGE13,"seats","staging-seat-record","seat-record")
        a = Observation(B12,"seats",11,"seats",110,"review-record",ref12)
        b = Observation(B13,"seats",10,"seats",225,"review-record",ref13)
        self.allow_machine(a)
        self.allow_machine(b)
        self.assertEqual(self.store.attach(self.machine,a)["state"],"attached")
        self.assertEqual(self.store.attach(self.manual,Observation(B12,"comments",True,"boolean",110,"review-record",
                                                                   image12))["state"],"attached")
        self.assertEqual(self.store.attach(self.machine,b)["state"],"attached")
        self.assertEqual(self.store.attach(self.manual,Observation(STAGE13,"seats",13,"seats",225,
                                                                   "review-record",stage))["state"],"attached")
        self.assertEqual(self.store.attach(self.machine,b), {"state":"duplicate"})
        self.assertEqual([(r.value,r.kind,r.modality) for r in self.store.list(self.manual,B12)],
                         [(11,"machine_checked","seat-record"),(True,"manual","screenshot")])
        self.assertEqual([r.value for r in self.store.list(self.manual,B13)], [10])
        self.assertEqual([r.value for r in self.store.list(self.manual,STAGE13)], [13])

    def test_wrong_build_env_assertion_units_value_type_clock_and_bytes_fail_closed(self):
        ref = self.source(B13,"seats","matching","seat-record")
        good = Observation(B13,"seats",10,"seats",225,"review-record",ref)
        bad = (
            replace(good,target=B12), replace(good,target=STAGE13),
            replace(good,assertion="comments",value=True,unit="boolean"), replace(good,unit="cents"),
            replace(good,value=True), replace(good,observed_at=199), replace(good,observed_at=301),
            replace(good,source=replace(ref,digest="a"*64)), replace(good,method="different"),
        )
        for attempt in bad:
            with self.subTest(attempt=attempt):
                self.assertEqual(self.store.attach(self.manual,attempt),{"state":"ineligible"})
        self.assertEqual(self.store.attach(self.manual,replace(good,target=replace(B13,decision_hash="b"*64))),
                         {"state":"unavailable"})
        self.assertEqual(self.store.list(self.manual,B13), ())

    def test_untrusted_sources_cannot_self_verify_and_reported_kind_is_not_elevated(self):
        self_ref = self.source(B13,"seats","self-source","seat-record",producer="independent-verifier")
        obs = Observation(B13,"seats",10,"seats",225,"review-record",self_ref)
        self.allow_machine(obs)
        self.assertEqual(self.store.attach(self.machine,obs),{"state":"ineligible"})
        other = self.source(B13,"seats","agent-source","seat-record",producer="fixture-agent")
        submitted = replace(obs,source=other)
        self.assertEqual(self.store.attach(self.machine,submitted),{"state":"ineligible"})
        self.assertEqual(self.store.attach(self.agent,submitted)["state"],"attached")
        self.allow_machine(submitted)
        self.assertEqual(self.store.attach(self.machine,submitted),{"state":"duplicate"})
        records = self.store.list(self.manual,B13)
        self.assertEqual(len(records),1)
        self.assertEqual((records[0].kind,records[0].collector,records[0].producer),
                         ("agent_reported","fixture-agent","fixture-agent"))

    def test_duplicate_origin_keeps_first_exact_provenance_but_other_origins_can_disagree(self):
        first = self.source(B12,"seats","a","seat-record",origin="billing-event-1",raw=b"10 seats")
        clone = self.source(B12,"seats","b","seat-record",origin="billing-event-1",raw=b"10 seats")
        independent = self.source(B12,"seats","c","seat-record",origin="billing-event-2")
        prior = Observation(B12,"seats",10,"seats",110,"review-record",first)
        self.assertEqual(self.store.attach(self.manual,prior)["state"],"attached")
        self.now += 5
        self.assertEqual(self.store.attach(self.agent,replace(prior,source=clone)),{"state":"duplicate"})
        self.assertEqual(self.store.attach(self.agent,replace(prior,source=clone,value=11)),{"state":"origin_conflict"})
        self.assertEqual(self.store.attach(self.manual,replace(prior,source=independent,value=11))["state"],"attached")
        read = self.store.list(self.manual,B12)
        self.assertEqual([(r.value,r.recorded_at,r.source.reference) for r in read],[(10,300,first.reference),(11,305,independent.reference)])

    def test_disable_intake_reopen_and_revocation_preserve_private_ledger(self):
        ref = self.source(B12,"note","manual-notes","walkthrough")
        obs = Observation(B12,"note","A shell command stays inert text.","text",150,"review-record",ref)
        self.store.attach(self.manual,obs)
        db = sqlite3.connect(self.db_path)
        self.addCleanup(db.close)
        readonly = self.open(db,enabled=False)
        self.assertEqual(readonly.attach(self.manual,obs),{"state":"unavailable"})
        self.assertEqual(readonly.list(self.manual,B12)[0].value,obs.value)
        self.assertEqual(readonly.list(object(),B12),())
        self.revoked.add(B12)
        self.assertEqual(readonly.list(self.manual,B12),())
        self.revoked.clear()
        original = self.sources.pop(ref.reference)
        self.assertEqual(readonly.list(self.manual,B12),())
        self.sources[ref.reference] = original
        self.assertEqual(len(readonly.list(self.manual,B12)),1)


if __name__ == "__main__":
    unittest.main()
