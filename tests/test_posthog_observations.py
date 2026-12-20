"""Offline fictional aggregate records, no networking, credentials, or raw events."""
from dataclasses import replace
from datetime import UTC, datetime
import json
import sqlite3
import unittest

from engine.python.posthog_observations import (
    Permit, PostHogFixtureObservations, Query, Threshold, compare, install_aggregate_schema,
)

QUERY = Query("fixture-workspace","firline",42,13,"saved-report","query-v1","activation",
              "metric-v1","a"*64,"annual-eligible","population-v1",
              (("plan","annual"),("region","in")),"UTC","weekly",30)
A_PERIOD = ("2026-12-07","2026-12-14")
B_PERIOD = ("2026-12-14","2026-12-21")


def at(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def payload(query,window, *, n=20,d=100,revision="source-r1",complete=True,suppressed=False,published=None):
    return dict(identity=query.identity(),start=window[0],end=window[1],complete=complete,suppressed=suppressed,
                revision=revision,published_at=published if published is not None else at(window[1]),
                numerator=n,denominator=d)


class PostHogObservationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        install_aggregate_schema(self.db)
        self.owner=object()
        self.now=at("2026-12-22")
        self.query=QUERY
        self.permit=Permit(QUERY,"grant-1","gen-1",self.now+600,True,True)
        self.rules={"watch":Threshold(QUERY.fingerprint,"watch",2200)}
        self.store=self.make()

    def make(self, *, enabled=True):
        def authorize(conn, owner, query):
            self.assertTrue(conn.in_transaction)
            return self.permit if owner is self.owner and query.fingerprint==self.query.fingerprint else None

        def threshold(conn,owner,query,identity):
            self.assertTrue(conn.in_transaction)
            return self.rules.get(identity) if owner is self.owner else None
        return PostHogFixtureObservations(self.db,authorize,threshold,lambda:self.now,enabled=enabled)

    def record(self, body, *, query=None, grant="grant-1", generation="gen-1"):
        current = query or self.query
        result = self.store.ingest(self.owner,current,body,grant=grant,generation=generation)
        self.assertEqual(result["state"],"recorded")
        return self.store.read(self.owner,current,result["id"])

    def test_fictional_20_to_24_percent_creates_one_threshold_question_without_causal_or_approval_claim(self):
        before=self.record(payload(QUERY,A_PERIOD))
        after=self.record(payload(QUERY,B_PERIOD,n=24))
        self.assertEqual(compare(before,after),{"state":"comparable","unit":"percentage_points",
                         "before":20.0,"after":24.0,"delta":4.0})
        result=self.store.consider_threshold(self.owner,QUERY,"watch",before.id,after.id)
        self.assertEqual((result["state"],result["authority"]),("question","review_only"))
        self.assertEqual(self.store.consider_threshold(self.owner,QUERY,"watch",before.id,after.id)["state"],"duplicate")
        revised=self.record(payload(QUERY,B_PERIOD,n=26,revision="source-r2"))
        self.assertEqual(self.store.consider_threshold(self.owner,QUERY,"watch",before.id,revised.id)["state"],"duplicate")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM posthog_local_questions_v1").fetchone(),(1,))

    def test_missing_suppressed_partial_or_small_samples_never_become_zero_or_retain_delta(self):
        before=self.record(payload(QUERY,A_PERIOD))
        modifications=(
            (dict(d=None),"missing_denominator"),(dict(d=0),"missing_denominator"),
            (dict(d=20,n=5),"insufficient_denominator"),(dict(suppressed=True),"suppressed"),
            (dict(complete=False),"partial_period"),(dict(published=at("2026-12-19")),"partial_period"),
            (dict(n=None),"missing_observation"),
        )
        for index,(args,state) in enumerate(modifications):
            after=self.record(payload(QUERY,B_PERIOD,revision=f"source-{index}",**args))
            self.assertEqual((after.status,after.numerator,after.denominator),(state,None,None))
            self.assertIsNone(compare(before,after)["delta"])
            self.assertEqual(self.store.consider_threshold(self.owner,QUERY,"watch",before.id,after.id),
                             {"state":"no_question"})
        zero=self.record(payload(QUERY,B_PERIOD,n=0,revision="measured-zero"))
        self.assertEqual(compare(before,zero)["after"],0.0)

    def test_definitions_cohorts_filters_and_project_are_exactly_scoped(self):
        before=self.record(payload(QUERY,A_PERIOD))
        for index,change in enumerate((dict(cohort="monthly-eligible"),dict(definition_revision="metric-v2"),
                                       dict(filters=(("plan","monthly"),)),dict(project=14),
                                       dict(population_revision="new-population"),dict(account=10),dict(zone="Asia/Kolkata"))):
            switched=replace(QUERY,**change)
            denied=self.store.ingest(self.owner,QUERY,payload(switched,B_PERIOD,n=24),grant="grant-1",generation="gen-1")
            self.assertEqual(denied,{"state":"unavailable"})
            self.query=switched
            self.permit=replace(self.permit,query=switched)
            after=self.record(payload(switched,B_PERIOD,n=24,revision=f"approved-new-{index}"))
            self.assertEqual(compare(before,after)["reason"],"definition_or_scope_changed")
            self.assertIsNone(compare(before,after)["delta"])
            self.assertIsNone(self.store.read(self.owner,switched,before.id))
            self.query=QUERY
            self.permit=replace(self.permit,query=QUERY)

    def test_calendar_months_require_full_matching_definition_but_not_equal_day_counts(self):
        month=replace(QUERY,cadence="monthly",zone="America/New_York")
        self.query=month
        self.permit=replace(self.permit,query=month,expires_at=at("2027-04-05"))
        self.now=at("2027-04-04")
        before=self.record(payload(month,("2027-02-01","2027-03-01"),published=at("2027-03-02")))
        partial=self.record(payload(month,("2027-03-01","2027-04-01"),n=24,published=at("2027-03-19")))
        self.assertEqual(partial.status,"partial_period")
        self.assertIsNone(compare(before,partial)["delta"])
        after=self.record(payload(month,("2027-03-01","2027-04-01"),n=24,revision="closed",published=at("2027-04-02")))
        self.assertEqual(compare(before,after)["delta"],4.0)

    def test_rejects_raw_events_pii_and_wrong_shape_without_persisting_payload(self):
        raw=payload(QUERY,A_PERIOD)
        for body in ({**raw,"events":[{"distinct_id":"fake@example.invalid"}]},
                     {**raw,"api_key":"credential-fixture"},
                     {**raw,"numerator":"email@example.invalid"},
                     {**raw,"denominator":True},
                     {**raw,"identity":{**raw["identity"],"raw_user":"example"}},
                     {**raw,"identity":{**raw["identity"],"project":True}},
                     {**raw,"start":"2026-12-08"}):
            self.assertEqual(self.store.ingest(self.owner,QUERY,body,grant="grant-1",generation="gen-1"),
                             {"state":"unavailable"})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM posthog_aggregate_observations_v1").fetchone(),(0,))
        with self.assertRaises(ValueError):
            replace(QUERY,filters=(("user_email","fake@example.invalid"),))

    def test_idempotence_drift_and_disabled_provider_retains_only_authorized_history(self):
        data=payload(QUERY,A_PERIOD)
        row=self.record(data)
        self.now += 10
        dup=self.store.ingest(self.owner,QUERY,data,grant="grant-1",generation="gen-1")
        self.assertEqual(dup,{"state":"duplicate","id":row.id})
        self.assertEqual(self.store.read(self.owner,QUERY,row.id).retrieved_at,row.retrieved_at)
        reuse=self.store.ingest(self.owner,QUERY,{**data,"numerator":21},grant="grant-1",generation="gen-1")
        self.assertEqual(reuse,{"state":"conflict"})
        self.permit=replace(self.permit,generation="gen-2")
        self.assertEqual(self.store.ingest(self.owner,QUERY,data,grant="grant-1",generation="gen-1"),
                         {"state":"unavailable"})
        self.permit=replace(self.permit,refresh=False)
        self.assertEqual(self.store.ingest(self.owner,QUERY,data,grant="grant-1",generation="gen-2"),
                         {"state":"unavailable"})
        disabled=self.make(enabled=False)
        self.assertEqual(disabled.read(self.owner,QUERY,row.id),row)
        self.assertIsNone(disabled.read(object(),QUERY,row.id))
        self.permit=replace(self.permit,retain=False)
        self.assertIsNone(disabled.read(self.owner,QUERY,row.id))
        saved,=self.db.execute("SELECT body FROM posthog_aggregate_observations_v1").fetchone()
        self.assertEqual(json.loads(saved)["grant"],"grant-1")
        self.assertEqual(json.loads(saved)["generation"],"gen-1")


if __name__ == "__main__":
    unittest.main()
