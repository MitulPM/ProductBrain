"""Sealed fixture: real SQLite restarts and fenced reads against a fake provider."""
from contextlib import closing
import os
from pathlib import Path
import signal
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep

if __package__:
    from .connector_contract import Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord
    from .durable_connector_sync import DisposableSync, _scope
else:
    from connector_contract import Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord
    from durable_connector_sync import DisposableSync, _scope


def lane(account):
    binding=Binding("fixture-connector","fixture-workspace","fixture-product",
                    ProviderIdentity("fixture-provider",account,"same-report"))
    return binding,Grant(binding,"fixture-owner-grant",1,frozenset({"count"}),100)


class Fake:
    def __init__(self,binding,value,second=False,overtake=None):
        self.identity=binding.identity
        self.value=value
        self.second=second
        self.overtake=overtake
        self.calls=0

    def probe(self):
        return self.identity

    def fetch_page(self,identity,cursor,limit):
        self.calls += 1
        if identity!=self.identity or cursor!=("fixture-next" if self.second else None) or limit<1:
            raise ValueError("Outside the fixed synthetic read.")
        if self.overtake:
            self.overtake()
        row=ProviderRecord("same-source","r2" if self.second else "r1",1,(("count",self.value),))
        return ProviderPage(identity,(row,),None if self.second else "fixture-next",self.second)


def _cut(path,binding,grant,now,value,phase):
    # Calls only from a single-threaded synthetic process after closing all
    # SQLite connections. The child reopens the fixture path in this temp
    # directory; no path is accepted from argv or external input.
    pid=os.fork()
    if pid==0:
        try:
            with closing(sqlite3.connect(path,isolation_level=None)) as conn:
                store=DisposableSync(conn)
                def before_commit():
                    if phase=="truncate":
                        os._exit(72)
                result=store.advance(Fake(binding,value,True),binding,grant,lambda:grant,lambda:now,
                                     ttl=4,before_commit=before_commit)
                os._exit(73 if result.state=="current" and result.new_revisions==1 else 1)
        except Exception:
            os._exit(1)
    deadline=monotonic()+3
    while monotonic()<deadline:
        ready,status=os.waitpid(pid,os.WNOHANG)
        if ready:
            return os.waitstatus_to_exitcode(status)
        sleep(.01)
    os.kill(pid,signal.SIGKILL)
    os.waitpid(pid,0)
    raise RuntimeError("The disposable sync replay did not settle.")


def replay():
    with TemporaryDirectory(prefix="productbrain-sync-fixture-") as root:
        path=Path(root)/"disposable.sqlite3"
        a,ga=lane("fixture-account-one")
        b,gb=lane("fixture-account-two")
        with closing(sqlite3.connect(path,isolation_level=None)) as conn:
            first=DisposableSync(conn)
            first.configure(a,ga,lambda:ga,lambda:10)
            first.configure(b,gb,lambda:gb,lambda:11)
            seeded_a=first.advance(Fake(a,3),a,ga,lambda:ga,lambda:10)
            seeded_b=first.advance(Fake(b,30),b,gb,lambda:gb,lambda:11)
        cut=_cut(path,a,ga,12,999,"truncate")
        clock=[14]
        with closing(sqlite3.connect(path,isolation_level=None)) as conn:
            waiting=DisposableSync(conn)
            no_lease_fetch=Fake(a,999,True)
            held=waiting.advance(no_lease_fetch,a,ga,lambda:ga,lambda:clock[0])
            saved=conn.execute("SELECT page,cursor,last_good_at FROM fixture_sync_lane WHERE scope=?",(_scope(a),)).fetchone()
            truncated=conn.execute("SELECT count(*) FROM fixture_sync_revisions WHERE scope=?",(_scope(a),)).fetchone()[0]
            deliveries=conn.execute("SELECT count(*) FROM fixture_sync_deliveries WHERE scope=?",(_scope(a),)).fetchone()[0]
            clock[0]=17
            won=[]
            def overtake():
                clock[0]=21
                with closing(sqlite3.connect(path,isolation_level=None)) as later:
                    winner=DisposableSync(later)
                    won.append(winner.advance(Fake(a,8,True),a,ga,lambda:ga,lambda:clock[0]))
            old=waiting.advance(Fake(a,18,True,overtake),a,ga,lambda:ga,lambda:clock[0],ttl=2)
            rows=conn.execute("SELECT payload FROM fixture_sync_revisions WHERE scope=? ORDER BY ordinal",(_scope(a),)).fetchall()
            other_before=waiting.status(b,gb,lambda:gb,lambda:clock[0])
        no_reply=_cut(path,b,gb,22,80,"committed")
        with closing(sqlite3.connect(path,isolation_level=None)) as conn:
            recovered=DisposableSync(conn)
            replayed=Fake(b,80,True)
            b_fresh=recovered.advance(replayed,b,gb,lambda:gb,lambda:23)
            a_fresh=recovered.status(a,ga,lambda:ga,lambda:23)
            b_revisions=conn.execute("SELECT count(*) FROM fixture_sync_revisions WHERE scope=?",(_scope(b),)).fetchone()[0]
            a_revisions=conn.execute("SELECT count(*) FROM fixture_sync_revisions WHERE scope=?",(_scope(a),)).fetchone()[0]
        return {
            "state":"durable_connector_sync_replay","fixture_only":True,
            "atomic_restart":cut==72 and seeded_a.state=="partial" and truncated==1 and deliveries==1,
            "last_good_retained":saved==(1,"fixture-next",10) and held.state=="leased" and held.last_good_at==10
                and no_lease_fetch.calls==0,
            "expired_fence_refused":old.state=="lease_lost" and len(won)==1 and won[0].state=="current"
                and won[0].last_good_at==21,
            "one_revision":len(rows)==2 and rows[-1][0]=='{"fields":[["count",8]],"state":"observed"}',
            "reply_loss_replay":no_reply==73 and b_fresh.state=="current" and b_fresh.last_good_at==22
                and replayed.calls==0 and a_revisions==2 and b_revisions==2,
            "account_isolated":seeded_b.state=="partial" and other_before.state=="partial"
                and other_before.last_good_at==11 and a_fresh.last_good_at==21,
        }
