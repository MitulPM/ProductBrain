"""Sealed offline PRB-069/073 replay. Approved policy bytes are never modified."""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .posthog_observations import Permit, PostHogFixtureObservations, Query, Threshold, compare, install_aggregate_schema
    from .reconsideration_rules import Aggregate as WatchAggregate, Basis, Rule, Watch, evaluate
else:
    from posthog_observations import Permit, PostHogFixtureObservations, Query, Threshold, compare, install_aggregate_schema
    from reconsideration_rules import Aggregate as WatchAggregate, Basis, Rule, Watch, evaluate

_OWNER = object()
_DATE = date.fromisoformat("2026-12-07")
_WEEK = 7*86400
_QUERY = Query("fixture-workspace","fixture-firline",42,13,"saved-report","query-v1","guest-engagement",
               "metric-v1","a"*64,"annual-eligible","population-v1",(("plan","annual"),),"UTC","weekly",30)
_WATCH = replace(_QUERY,query_id="engagement-count-report",metric="eligible-comment-sessions",definition_hash="b"*64)
_ORIGINAL = b"Fixture decision v4: preserved policy and rationale.\r\n"


def _window(index):
    first = _DATE + timedelta(days=7*index)
    return first.isoformat(),(first+timedelta(days=7)).isoformat()


def _epoch(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())


def _payload(query,index,numerator,denominator,revision,*,complete=True):
    start,end = _window(index)
    return {"identity":query.identity(),"start":start,"end":end,"complete":complete,"suppressed":False,
            "revision":revision,"published_at":_epoch(end),"numerator":numerator,"denominator":denominator}


def _basis(query, permit):
    # Watch the exact aggregate numerator, not the displayed percent. Query
    # fingerprint binds cohort/filters/snapshot definition, denominator and zone.
    return Basis(query.workspace,query.product,query.metric,query.definition_hash,query.cohort,
                 query.population_revision,query.fingerprint,"count",permit.generation,"weekly-utc",
                 _WEEK,_epoch(_DATE.isoformat()),query.minimum_denominator)


def _watch_row(query, row, permit):
    if row is None or row.query!=query.fingerprint:
        return None
    return WatchAggregate(_basis(query,permit),_epoch(row.start),_epoch(row.end),row.retrieved_at,
                          row.status=="observed",row.status=="suppressed",row.numerator,row.denominator,row.id)


def replay():
    with TemporaryDirectory(prefix="pb-aggregate-watch-") as scratch:
        path = Path(scratch)/"fictional-aggregates.sqlite"
        now = _epoch(_window(6)[1])+60
        different_cohort = replace(_WATCH,cohort="monthly-eligible")
        changed_definition = replace(_QUERY,definition_revision="metric-v2")
        permits = {item.fingerprint:Permit(item,"fixture-owner-grant","generation-1",now+600,True,True)
                   for item in (_QUERY,_WATCH,different_cohort,changed_definition)}

        def authorize(current, actor, query):
            if not current.in_transaction or actor is not _OWNER:
                return None
            return permits.get(query.fingerprint)

        def threshold(current,actor,query,rule_id):
            if current.in_transaction and actor is _OWNER and query.fingerprint==_QUERY.fingerprint and rule_id=="count-watch":
                return Threshold(query.fingerprint,rule_id,2200)
            return None

        with closing(sqlite3.connect(path)) as db:
            install_aggregate_schema(db)
            with db:
                db.execute("CREATE TABLE fixture_approved_policy (body BLOB NOT NULL)")
                db.execute("INSERT INTO fixture_approved_policy VALUES (?)",(_ORIGINAL,))
            ledger = PostHogFixtureObservations(db,authorize,threshold,lambda:now,enabled=True)

            def admit(query,index,n,d,revision,**values):
                current = permits[query.fingerprint]
                answer = ledger.ingest(_OWNER,query,_payload(query,index,n,d,revision,**values),
                                       grant=current.grant,generation=current.generation)
                if answer["state"] not in ("recorded","duplicate"):
                    raise ValueError("The offline aggregate did not pass its authored fixture contract.")
                return ledger.read(_OWNER,query,answer["id"])

            before = admit(_QUERY,0,20,100,"comparison-r1")
            after = admit(_QUERY,1,24,100,"comparison-r1")
            positive = compare(before,after)
            missing = admit(_QUERY,1,24,None,"denominator-missing")
            revision = admit(changed_definition,1,24,100,"approved-definition-v2")
            delta_exact = positive == {"state":"comparable","unit":"percentage_points",
                                       "before":20.0,"after":24.0,"delta":4.0}
            suppress_delta = (missing.numerator is None and missing.denominator is None
                              and compare(before,missing)["delta"] is None
                              and compare(before,revision)["delta"] is None)
            opened = ledger.consider_threshold(_OWNER,_QUERY,"count-watch",before.id,after.id)
            repeat = ledger.consider_threshold(_OWNER,_QUERY,"count-watch",before.id,after.id)
            after_r2 = admit(_QUERY,1,25,100,"comparison-r2")
            corrected = ledger.consider_threshold(_OWNER,_QUERY,"count-watch",before.id,after_r2.id)
            one_question = (opened["state"]=="question" and opened["authority"]=="review_only"
                            and repeat["state"]==corrected["state"]=="duplicate" and opened["id"]==corrected["id"]
                            and db.execute("SELECT COUNT(*) FROM posthog_local_questions_v1").fetchone()==(1,))

            rows = tuple(admit(_WATCH,index,value,1000,"fixture-count-sequence")
                         for index,value in enumerate((100,140,160,90,105)))
            partial = admit(_WATCH,5,90,1000,"incomplete-reset",complete=False)
            wrong_scope = admit(different_cohort,5,90,1000,"other-cohort")
            valid_reset = admit(_WATCH,5,90,1000,"complete-reset")
            retained_permit = permits[_WATCH.fingerprint]
            basis = _basis(_WATCH,retained_permit)
            rule = Rule("fixture-reconsider",basis,"fixture-decision-v4","fixture-approved-reasoning","gt",100,"lte",100)
            watch = Watch(rule.fingerprint)

            def permitted(row):
                current = permits[_WATCH.fingerprint]
                return (current.refresh and now<current.expires_at
                        and _watch_row(_WATCH,ledger.read(_OWNER,_WATCH,row.proof),current)==row)

            def assess(state,row,*,query=_WATCH,enabled=True):
                return evaluate(state,rule,_watch_row(query,row,permits[query.fingerprint]),now=now,enabled=enabled,
                                approved=lambda candidate:candidate==rule,permitted=permitted)

            sequence = []
            unchanged_policy = True
            for row in rows:
                result = assess(watch,row)
                sequence.append(result["status"])
                watch = result["watch"]
                unchanged_policy = unchanged_policy and result["policy_changed"] is False
            events = watch.events
            two_episodes = (sequence==["baseline-recorded","open","still-open","reset","open"]
                            and tuple(event.state for event in events)==("open","reset","open")
                            and events[0].episode==events[1].episode and events[0].episode!=events[2].episode)
            reasoning = len(events)==3 and all(event.reasoning_ref==rule.reasoning_ref for event in events)
            wait_partial = assess(watch,partial)
            deny_scope = assess(watch,wrong_scope,query=different_cohort)
            pause = assess(watch,valid_reset,enabled=False)
            duplicate_sample = assess(watch,rows[-1])
            permits[_WATCH.fingerprint] = replace(retained_permit,expires_at=now)
            deny_expired = assess(watch,valid_reset)
            denied_ingest = ledger.ingest(_OWNER,_WATCH,_payload(_WATCH,5,160,1000,"late-replay"),
                grant=retained_permit.grant,generation=retained_permit.generation)
            history = PostHogFixtureObservations(db,authorize,threshold,lambda:now,enabled=False)
            retained = history.read(_OWNER,_WATCH,rows[1].id)==rows[1]
            no_update = all(result["watch"]==watch and result["event"] is None and result["policy_changed"] is False
                            for result in (wait_partial,deny_scope,pause,deny_expired,duplicate_sample))
            immutable = db.execute("SELECT body FROM fixture_approved_policy").fetchone()==(_ORIGINAL,)
    return {
        "state":"aggregate_reconsideration_replay","fixture_only":True,"delta_exact":delta_exact,
        "comparison_suppressed":suppress_delta,"threshold_question_once":one_question,"two_episodes":two_episodes,
        "reasoning_linked":reasoning,"partial_reset_blocked":wait_partial["status"]=="waiting-for-complete-evidence",
        "wrong_and_expired_denied":deny_scope["status"]=="unavailable" and deny_expired["status"]=="unavailable"
             and denied_ingest["state"]=="unavailable",
        "suspended_history_retained":pause["status"]=="suspended" and duplicate_sample["status"]=="duplicate" and retained and no_update,
        "no_policy_change":unchanged_policy and immutable and no_update,
    }
