"""Golden and adverse synthetic build verification through the actual evaluator."""
from dataclasses import replace
from hashlib import sha256
import sqlite3
import unittest

from engine.python.implementation_evidence import (
    Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, ObservationRecord,
    SourceFacts, Target, install_evidence_schema,
)
from engine.python.outcome_evaluation import Coverage, ExpectedAssertion, ProofRule, evaluate

B12 = Target("fixture-workspace","firline","a"*64,"guest-comment","build-12","linux-qa")
B13 = replace(B12,build="build-13")
UI = ProofRule("manual","walkthrough","screenshot")
BILLING = ProofRule("machine_checked","seat-check","seat-record")


def artifact(stamp, *, digest=None, binary=False):
    digest = digest or sha256(stamp.encode()).hexdigest()
    return Artifact(stamp+("#artifact" if binary else "#text"),digest,
                    None if binary else 1,None if binary else 1)


def expected(target=B12):
    return (
        ExpectedAssertion(target,"comments",True,"boolean","interaction",70,(UI,)),
        ExpectedAssertion(target,"seats",10,"seats","billing",70,(BILLING,)),
    )


def row(target, identity, value, observed=120, *, stamp="evidence", kind=None, method=None,
        modality=None, origin=None, digest=None, unit=None):
    seats = identity == "seats"
    return ObservationRecord(target,identity,value,unit or ("seats" if seats else "boolean"),observed,observed+1,
                             method or ("seat-check" if seats else "walkthrough"),
                             artifact(stamp,digest=digest,binary=not seats),
                             kind or ("machine_checked" if seats else "manual"),
                             "independent-verifier" if seats else "fixture-owner",
                             modality or ("seat-record" if seats else "screenshot"),origin or stamp,"fixture-producer")


def run(target, observations, *, now=150, built=100, complete=True, available=True, authorize=lambda _:True):
    result = evaluate(target,expected(target),observations,Coverage(target,available,complete),
                      now=now,built_at=built,authorized=authorize)
    return result, {item["id"]:item for item in result["checks"]}


class OutcomeEvaluationTests(unittest.TestCase):
    def test_real_ledger_build_12_seat_11_mismatches_and_build_13_passes_without_overwrite(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        install_evidence_schema(db)
        owner, checker = object(), object()
        facts = {}

        def authorize(current, token, target):
            self.assertTrue(current.in_transaction)
            if token is owner:
                return Collector(target,"fixture-owner","manual",True,True)
            if token is checker:
                return Collector(target,"independent-verifier","machine_checked",True,True)
            return None

        def catalog(current, target, identity):
            self.assertTrue(current.in_transaction)
            return CatalogAssertion(target,identity,100 if target == B12 else 200,
                                    "seats" if identity == "seats" else "boolean",int if identity == "seats" else bool)

        def source(current, collector, source):
            self.assertTrue(current.in_transaction)
            return facts.get(source.reference)

        matched = set()
        clock = [145]
        store = ImplementationEvidence(db,authorize,catalog,source,
                    lambda db, collector, observation, source: (observation,source) in matched,
                    lambda: clock[0],enabled=True)
        last = {}
        for build, measured, observed in ((B12,11,120),(B13,10,220)):
            clock[0] = observed + 25
            for assertion, value in (("comments",True),("seats",measured)):
                item = row(build,assertion,value,observed,stamp=f"{build.build}-{assertion}")
                report = Observation(item.target,item.assertion,item.value,item.unit,item.observed_at,item.method,item.source)
                source_facts = SourceFacts(item.target,item.assertion,item.source,item.origin,item.producer,item.method,item.modality)
                facts[item.source.reference] = source_facts
                matched.add((report,source_facts))
                token = checker if assertion == "seats" else owner
                self.assertEqual(store.attach(token,report)["state"],"attached")
                self.assertEqual(store.attach(token,report),{"state":"duplicate"})
            last[build] = store.list(owner,build)
        combination = (*last[B12], *last[B13])
        old, c12 = run(B12,combination,now=170,authorize=last[B12].__contains__)
        new, c13 = run(B13,combination,now=248,built=200,authorize=last[B13].__contains__)
        self.assertFalse(old["all_pass"])
        self.assertEqual(c12["comments"]["status"],"pass")
        self.assertEqual(c12["seats"]["status"],"mismatch")
        self.assertEqual([item["value"] for item in c12["seats"]["evidence"]],[11])
        self.assertTrue(new["all_pass"])
        self.assertEqual([item["value"] for item in c13["seats"]["evidence"]],[10])
        self.assertEqual(store.list(owner,B12),last[B12])

        # Revocation of an otherwise in-scope source must not look like complete proof.
        hidden = row(B13,"seats",11,220,stamp="b13-now-withheld")
        hidden_report = Observation(hidden.target,hidden.assertion,hidden.value,hidden.unit,
                                    hidden.observed_at,hidden.method,hidden.source)
        hidden_facts = SourceFacts(hidden.target,hidden.assertion,hidden.source,hidden.origin,
                                   hidden.producer,hidden.method,hidden.modality)
        facts[hidden.source.reference] = hidden_facts
        matched.add((hidden_report,hidden_facts))
        self.assertEqual(store.attach(checker,hidden_report)["state"],"attached")
        self.assertTrue(store.read_snapshot(owner,B13).complete)
        facts.pop(hidden.source.reference)
        scoped = store.read_snapshot(owner,B13)
        self.assertTrue(scoped.available)
        self.assertFalse(scoped.complete)
        self.assertEqual(scoped.records,last[B13])
        refused = evaluate(B13,expected(B13),scoped.records,Coverage.from_snapshot(scoped),
                           built_at=200,now=248,authorized=scoped.records.__contains__)
        self.assertFalse(refused["all_pass"])
        self.assertEqual({item["status"] for item in refused["checks"]},{"missing"})

        # A corrupted record can also conceal an in-scope conflict.
        with db:
            db.execute("UPDATE implementation_observations_v1 SET record=? WHERE origin=?",
                       ("damaged json",hidden.origin))
        self.assertFalse(store.read_snapshot(owner,B13).complete)
        self.assertFalse(store.read_snapshot(object(),B13).available)

    def test_screenshot_and_agent_claim_cannot_clear_billing(self):
        screenshot = row(B12,"seats",10,kind="manual",method="walkthrough",modality="screenshot")
        agent = row(B12,"seats",10,kind="agent_reported")
        comments = row(B12,"comments",True,stamp="view")
        result, checks = run(B12,(screenshot,agent,comments))
        self.assertEqual(checks["comments"]["status"],"pass")
        self.assertEqual(checks["seats"]["status"],"missing")
        self.assertEqual(checks["seats"]["evidence"],[])
        self.assertFalse(result["all_pass"])
        with self.assertRaises(ValueError):
            replace(expected()[1],permitted=(UI,))
        with self.assertRaises(ValueError):
            ProofRule("agent_reported","seat-check","seat-record")

    def test_wrong_env_build_decision_type_and_denied_proof_do_not_leak(self):
        good = row(B12,"seats",10)
        wrong = (
            replace(good,target=B13), replace(good,target=replace(B12,environment="other")),
            replace(good,target=replace(B12,decision_hash="c"*64)), replace(good,target=replace(B12,case="other")),
            replace(good,value=True), replace(good,unit="invoices"), replace(good,producer="independent-verifier"),
            replace(good,producer=None), replace(good,observed_at=99), replace(good,recorded_at=151),
        )
        visited = []
        def denied(item):
            visited.append(item)
            return False
        _, checks = run(B12,(*wrong,good),authorize=denied)
        self.assertEqual(visited,[good])
        self.assertEqual(checks["seats"]["status"],"missing")
        self.assertEqual(checks["seats"]["evidence"],[])

    def test_explicit_unknown_gaps_and_exact_freshness_boundary(self):
        observed = row(B12,"seats",10,120)
        _, at = run(B12,(observed,),now=190)
        _, past = run(B12,(observed,),now=191)
        self.assertEqual(at["seats"]["status"],"pass")
        self.assertEqual(past["seats"]["status"],"stale")
        self.assertEqual(past["seats"]["historical_evidence"][0]["source"]["reference"],observed.source.reference)
        _, partial = run(B12,(observed,),complete=False)
        self.assertEqual(partial["seats"]["status"],"missing")
        self.assertEqual(partial["seats"]["reason"],"coverage_incomplete")
        _, unsafe = run(B12,(replace(observed,value=11),),complete=False)
        self.assertEqual(unsafe["seats"]["status"],"mismatch")
        _, off = run(B12,(observed,),complete=False,available=False)
        self.assertEqual(off["seats"]["reason"],"verification_unavailable")

    def test_conflict_retains_both_originals_but_duplicate_success_does_not_vote(self):
        expected_value = row(B12,"seats",10,stamp="reported-ten")
        contrary = row(B12,"seats",11,stamp="reported-eleven",origin=expected_value.origin)
        alias = replace(expected_value,source=artifact("duplicate-alias",digest=expected_value.source.digest),recorded_at=122)
        other_origin_alias = replace(alias,origin="also-same-bytes")
        _, checks = run(B12,(other_origin_alias,alias,contrary,expected_value))
        self.assertEqual(checks["seats"]["status"],"conflicting")
        self.assertEqual({item["source"]["reference"] for item in checks["seats"]["evidence"]},
                         {expected_value.source.reference,contrary.source.reference})
        self.assertEqual({item["value"] for item in checks["seats"]["evidence"]},{10,11})

    def test_duplicate_does_not_refresh_old_observation_or_hide_independent_positive(self):
        first = row(B12,"seats",10,110,stamp="old")
        same_event_later = replace(first,observed_at=185,recorded_at=186,
                                   source=artifact("new-name",digest=first.source.digest))
        _, checks = run(B12,(same_event_later,first),now=190)
        self.assertEqual(checks["seats"]["status"],"stale")
        new = row(B12,"seats",10,185,stamp="different-event")
        _, checks = run(B12,(same_event_later,first,new),now=190)
        self.assertEqual(checks["seats"]["status"],"pass")
        self.assertEqual(len(checks["seats"]["historical_evidence"]),1)


if __name__ == "__main__":
    unittest.main()
