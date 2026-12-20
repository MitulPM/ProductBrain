from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.connector_contract import (
    Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord, RateLimited, Retryable,
)
from engine.python.durable_connector_sync import DisposableSync, SyncUnavailable


class Clock:
    now = 10

    def __call__(self):
        return self.now


def make_scope(account):
    return Binding("watch", "workspace", "product", ProviderIdentity("fixture-provider", account, "same-report"))


def row(version, value, observed=1, source="same-source"):
    return ProviderRecord(source,version,observed,(("count",value), ("api_key","DO NOT PERSIST OR RETURN")))


class Provider:
    def __init__(self,binding,pages,hook=None):
        self.identity=binding.identity
        self.pages=pages
        self.calls=[]
        self.probes=0
        self.hook=hook

    def probe(self):
        self.probes+=1
        return self.identity

    def fetch_page(self,identity,cursor,limit):
        self.calls.append((identity,cursor,limit))
        if self.hook:
            self.hook()
        page=self.pages[cursor]
        if isinstance(page,Exception):
            raise page
        return ProviderPage(*page)


@contextmanager
def harness():
    with TemporaryDirectory() as work,ExitStack() as retained:
        db=Path(work)/"disposable-sync.sqlite3"
        def reopen():
            conn=retained.enter_context(closing(sqlite3.connect(db,isolation_level=None)))
            return DisposableSync(conn),conn
        scope=make_scope("account-a")
        allowed=Grant(scope,"read-grant",1,frozenset({"count"}),1000)
        current=[allowed]
        clock=Clock()
        watch,conn=reopen()
        watch.configure(scope,allowed,lambda:current[0],clock)
        yield watch,conn,scope,allowed,current,clock,reopen


class DurableConnectorSyncTest(unittest.TestCase):
    def test_restart_resumes_exact_cursor_dedupes_overlap_and_preserves_freshness(self):
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            identity=scope.identity
            provider=Provider(scope,{None:(identity,(row("v1",3),),"cursor-2",False),
                "cursor-2":(identity,(row("v1",3),row("v2",3,5)),"cursor-3",False),
                "cursor-3":(identity,(row("v3",4,11),),None,True)})
            first=watch.advance(provider,scope,grant,lambda:current[0],clock)
            self.assertEqual((first.state,first.last_good_at,first.new_revisions),("partial",10,1))
            clock.now=11
            watch,_=reopen()
            overlap=watch.advance(provider,scope,grant,lambda:current[0],clock)
            self.assertEqual((overlap.state,overlap.last_good_at,overlap.new_revisions),("partial",11,0))
            clock.now=12
            watch,_=reopen()
            result=watch.advance(provider,scope,grant,lambda:current[0],clock)
            self.assertEqual((result.state,result.last_good_at,result.new_revisions),("current",12,1))
            watch,_=reopen()
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"current")
            self.assertEqual([item[1] for item in provider.calls],[None,"cursor-2","cursor-3"])
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_deliveries").fetchone()[0],3)
            self.assertNotIn("api_key",repr(db.execute("SELECT payload FROM fixture_sync_revisions").fetchall()))

    def test_expired_lease_can_be_taken_and_late_fence_cannot_commit(self):
        with harness() as (old,db,scope,grant,current,clock,reopen):
            worker,_=reopen()
            identity=scope.identity
            fresh=Provider(scope,{None:(identity,(row("v1",7),),None,True)})
            seen=[]
            def overtake():
                seen.append(worker.advance(fresh,scope,grant,lambda:current[0],clock).state)
                clock.now+=4
                seen.append(worker.advance(fresh,scope,grant,lambda:current[0],clock).state)
            stale=Provider(scope,{None:(identity,(row("v1",2),),None,True)},overtake)
            outcome=old.advance(stale,scope,grant,lambda:current[0],clock,ttl=2)
            self.assertEqual(seen,["leased","current"])
            self.assertEqual(outcome.state,"lease_lost")
            self.assertEqual(len(fresh.calls),1)
            self.assertEqual(db.execute("SELECT payload FROM fixture_sync_revisions").fetchall(),[('{"fields":[["count",7]],"state":"observed"}',)])

    def test_full_disk_before_commit_rolls_back_observations_and_cursor(self):
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            identity=scope.identity
            provider=Provider(scope,{None:(identity,(row("v1",3),),"next",False),
                "next":(identity,(row("v2",7),),None,True)})
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).last_good_at,10)
            def disk_full():
                raise sqlite3.OperationalError("private path should not escape")
            clock.now=11
            failure=watch.advance(provider,scope,grant,lambda:current[0],clock,before_commit=disk_full)
            self.assertEqual((failure.state,failure.last_good_at),("storage_unavailable",10))
            self.assertNotIn("private path",repr(failure))
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],1)
            replacement,_=reopen()
            clock.now=12
            self.assertEqual(replacement.advance(provider,scope,grant,lambda:current[0],clock).new_revisions,1)
            self.assertEqual([call[1] for call in provider.calls],[None,"next","next"])

    def test_bad_cursor_and_mutated_duplicates_fail_closed_without_fetch_or_partial_commit(self):
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            provider=Provider(scope,{None:(scope.identity,(row("v1",2),),"next",False)})
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"partial")
            db.execute("UPDATE fixture_sync_lane SET cursor='forged'").close()
            restarted,_=reopen()
            self.assertEqual(restarted.advance(provider,scope,grant,lambda:current[0],clock).state,"reset_required")
            self.assertEqual(len(provider.calls),1)
        with harness() as (watch,db,scope,grant,current,clock,_):
            provider=Provider(scope,{None:(scope.identity,(row("v1",2),),"next",False),
                "next":(scope.identity,(row("v1",9),row("v2",4)),None,True)})
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"partial")
            clock.now=12
            stale=watch.advance(provider,scope,grant,lambda:current[0],clock)
            self.assertEqual((stale.state,stale.last_good_at),("provider_stale",10))
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT cursor FROM fixture_sync_lane").fetchone()[0],"next")

    def test_revocation_mid_read_or_expiry_at_commit_and_queued_cancel_stop_effects(self):
        for situation in ("mid-read","expiry","queued"):
            with self.subTest(situation=situation),harness() as (watch,db,scope,grant,current,clock,_):
                provider=Provider(scope,{None:(scope.identity,(row("v1",2),),"next",False)})
                if situation=="mid-read":
                    provider.hook=lambda:current.__setitem__(0,None)
                expire=lambda:setattr(clock,"now",1001)
                result=watch.advance(provider,scope,grant,lambda:current[0],clock,ttl=120,
                    before_commit=expire if situation=="expiry" else lambda:None,cancelled=lambda:situation=="queued")
                self.assertEqual(result.state,"cancelled" if situation=="queued" else "revoked")
                self.assertEqual(len(provider.calls),0 if situation=="queued" else 1)
                self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],0)
                self.assertIsNone(db.execute("SELECT cursor FROM fixture_sync_lane").fetchone()[0])

    def test_account_isolation_pause_and_provider_identity_drift_preserve_previous_timestamp(self):
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            other=make_scope("account-b")
            other_grant=replace(grant,binding=other)
            watch.configure(other,other_grant,lambda:other_grant,clock)
            first=Provider(scope,{None:(scope.identity,(row("v1",1),),"same-cursor",False),
                "same-cursor":(other.identity,(row("v2",9),),None,True)})
            second=Provider(other,{None:(other.identity,(row("v1",7),),"same-cursor",False)})
            watch.advance(first,scope,grant,lambda:current[0],clock)
            clock.now=11
            watch.advance(second,other,other_grant,lambda:other_grant,clock)
            self.assertEqual(watch.pause(scope,grant,lambda:current[0],clock).state,"paused")
            watch,_=reopen()
            self.assertEqual(watch.advance(first,scope,grant,lambda:current[0],clock).state,"paused")
            self.assertEqual(watch.status(other,other_grant,lambda:other_grant,clock).last_good_at,11)
            watch.resume(scope,grant,lambda:current[0],clock)
            result=watch.advance(first,scope,grant,lambda:current[0],clock)
            self.assertEqual((result.state,result.last_good_at),("provider_stale",10))
            self.assertEqual([call[1] for call in first.calls],[None,"same-cursor"])
            self.assertEqual(db.execute("SELECT count(DISTINCT scope) FROM fixture_sync_revisions").fetchone()[0],2)

    def test_retry_hint_backoff_jitter_restart_and_bounded_exhaustion(self):
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            provider=Provider(scope,{None:RateLimited(16)})
            result=watch.advance(provider,scope,grant,lambda:current[0],clock,jitter=lambda n:n-1)
            self.assertEqual((result.state,result.retry_at),("cooldown",26))
            watch,_=reopen()
            clock.now=25
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"cooldown")
            self.assertEqual(len(provider.calls),1)
            provider.pages[None]=Retryable("private failure")
            for attempt in range(2,5):
                clock.now=result.retry_at
                result=watch.advance(provider,scope,grant,lambda:current[0],clock,jitter=lambda n:n-1)
                self.assertEqual(result.retry_at,clock.now+2**attempt+2**(attempt-1)-1)
            clock.now=result.retry_at
            result=watch.advance(provider,scope,grant,lambda:current[0],clock,jitter=lambda n:n-1)
            self.assertEqual(result.state,"retry_exhausted")
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"retry_exhausted")
            self.assertEqual(len(provider.calls),5)
            self.assertIsNone(db.execute("SELECT last_good_at FROM fixture_sync_lane").fetchone()[0])

    def test_real_process_exit_before_fetch_before_commit_and_after_commit_is_restartable(self):
        # The child receives a disposable test path only. It uses no account
        # handle, network service, job runner or ordinary ProductBrain data.
        child = r"""
from engine.python.connector_contract import Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord
from engine.python.durable_connector_sync import DisposableSync
import os, sqlite3, sys

path, phase, now = sys.argv[1:]
clock=lambda: int(now)
binding=Binding("watch","workspace","product",ProviderIdentity("fixture-provider","account-a","same-report"))
grant=Grant(binding,"read-grant",1,frozenset({"count"}),1000)
class Fake:
    def probe(self):
        if phase=="before-fetch":
            os._exit(71)
        return binding.identity
    def fetch_page(self, identity, cursor, limit):
        assert cursor=="next"
        return ProviderPage(identity,(ProviderRecord("same-source","v2",4,(("count",8),)),),None,True)
db=sqlite3.connect(path,isolation_level=None)
watch=DisposableSync(db)
def cutoff():
    if phase=="before-commit":
        os._exit(72)
result=watch.advance(Fake(),binding,grant,lambda:grant,clock,ttl=6,before_commit=cutoff)
assert result.state=="current" and result.new_revisions==1
os._exit(73)
"""
        with harness() as (watch,db,scope,grant,current,clock,reopen):
            path=db.execute("PRAGMA database_list").fetchone()[2]
            provider=Provider(scope,{None:(scope.identity,(row("v1",3),),"next",False)})
            self.assertEqual(watch.advance(provider,scope,grant,lambda:current[0],clock).state,"partial")
            root=Path(__file__).resolve().parents[1]
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1",PYTHONPATH=str(root))
            def cut(phase,now,code):
                gone=subprocess.run([sys.executable,"-c",child,path,phase,str(now)],cwd=root,env=env,capture_output=True,timeout=8)
                self.assertEqual(gone.returncode,code,gone.stderr)
            cut("before-fetch",11,71)
            restarted,_=reopen()
            clock.now=14
            self.assertEqual(restarted.advance(provider,scope,grant,lambda:current[0],clock).state,"leased")
            self.assertEqual(db.execute("SELECT page,cursor,last_good_at FROM fixture_sync_lane").fetchone(),(1,"next",10))
            cut("before-commit",18,72)
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_deliveries").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT page,cursor,last_good_at FROM fixture_sync_lane").fetchone(),(1,"next",10))
            cut("after-commit",25,73)
            restarted,_=reopen()
            clock.now=26
            outcome=restarted.advance(provider,scope,grant,lambda:current[0],clock)
            self.assertEqual((outcome.state,outcome.last_good_at,outcome.new_revisions),("current",25,0))
            self.assertEqual(len(provider.calls),1)
            self.assertEqual(db.execute("SELECT count(*) FROM fixture_sync_revisions").fetchone()[0],2)
