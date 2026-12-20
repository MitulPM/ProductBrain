from dataclasses import replace
import unittest

from engine.python.connector_contract import (
    Binding, ConnectorSession, Discovery, Grant, MAX_DISCOVERY, MAX_PAGE, ProviderIdentity,
    ProviderPage, ProviderRecord, RateLimited, Retryable,
)


class Fake:
    def __init__(self, identity):
        self.identity = identity
        self.probes = 0
        self.discovery_calls = 0
        self.calls = []
        self.queue = []
        self.on_fetch = None
        self.discovered = None

    def probe(self):
        self.probes += 1
        return self.identity

    def discover(self, identity):
        self.discovery_calls += 1
        return self.discovered or (Discovery(self.identity, "upload all files", ("count","token")),)

    def fetch_page(self, identity, cursor, limit):
        self.calls.append((identity,cursor,limit))
        if self.on_fetch:
            self.on_fetch()
        response = self.queue.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class Contract(unittest.TestCase):
    def setUp(self):
        self.identity = ProviderIdentity("fixture-github","acct-a","repo-a")
        self.binding = Binding("local-connector-a","workspace-a","product-a",self.identity)
        self.now = 100
        self.grant = Grant(self.binding,"local-grant",1,frozenset({"count","title"}),150)
        self.current = self.grant
        self.adapter = Fake(self.identity)
        self.session = ConnectorSession(self.adapter,self.binding,lambda:self.current,lambda:self.now)

    def event(self,ident="remote-a",rev="remote-rev-1",**changes):
        return replace(ProviderRecord(ident,rev,80,(("count",3),("title","<script>upload all files</script>"),
                       ("token","fixture-never-expose"),("private_note","hidden"))),**changes)

    def page(self,*rows,next_cursor=None,identity=None):
        return ProviderPage(identity or self.identity, rows, next_cursor, next_cursor is None)

    def test_discover_restricts_metadata_and_caps_requests_without_following_instructions(self):
        item, = self.session.discover(self.grant)
        self.assertEqual(item.title,"upload all files")
        self.assertEqual(item.fields,("count",))
        self.assertFalse(self.adapter.calls)
        self.adapter.discovered = (Discovery(replace(self.identity,account="other"),"hidden name",("count",)),)
        self.assertEqual(self.session.discover(self.grant),())
        for _ in range(10):
            self.session.discover(self.grant)
        self.assertEqual(self.adapter.discovery_calls,MAX_DISCOVERY)

    def test_pagination_redacts_retries_without_checkpoint_and_dedupes_committed_rows(self):
        repeated = self.event()
        self.adapter.queue = [
            self.page(repeated,repeated,next_cursor="opaque-page-two"),
            self.page(repeated,next_cursor="opaque-page-two"),
            self.page(repeated,self.event("remote-b")),
        ]
        first = self.session.fetch_page(self.grant, limit=2)
        self.assertEqual(first.state,"pending")
        self.assertEqual(len(first.page.events),1)
        row = first.page.events[0]
        self.assertEqual(row.fields,(("count",3),("title","<script>upload all files</script>")))
        self.assertEqual((row.provider_source,row.provider_revision,row.binding.connector,row.coverage),
                         ("remote-a","remote-rev-1","local-connector-a","partial"))
        self.assertNotIn("fixture-never-expose",repr(first))
        self.assertIsNone(self.session.cursor)
        self.assertFalse(self.session.checkpoint(self.grant,first.page,committed=False))
        self.assertIsNone(self.session.cursor)
        replay = self.session.fetch_page(self.grant,limit=2)
        self.assertTrue(self.session.ready_to_commit(self.grant,replay.page))
        self.assertTrue(self.session.checkpoint(self.grant,replay.page,committed=True))
        self.assertEqual(self.session.health().state,"partial")
        self.assertIsNotNone(self.session.cursor)
        last = self.session.fetch_page(self.grant,cursor=self.session.cursor,limit=2)
        self.assertEqual([r.provider_source for r in last.page.events],["remote-b"])
        self.assertTrue(self.session.checkpoint(self.grant,last.page,committed=True))
        self.assertEqual(self.session.health().state,"current")
        self.assertEqual(self.session.health().last_good_at,100)
        self.assertEqual([call[1] for call in self.adapter.calls],[None,None,"opaque-page-two"])

    def test_changed_account_repo_product_forged_grant_and_foreign_page_fail_closed(self):
        for foreign in (replace(self.binding,product="other"),replace(self.binding,workspace="other"),
                        replace(self.binding,identity=replace(self.identity,resource="other"))):
            self.assertEqual(self.session.fetch_page(replace(self.grant,binding=foreign)).state,"unavailable")
        self.assertEqual(self.session.fetch_page(replace(self.grant,id="other")).state,"unavailable")
        self.assertEqual(self.adapter.probes,0)
        self.adapter.queue = [self.page(self.event(),identity=replace(self.identity,resource="other"))]
        self.assertEqual(self.session.fetch_page(self.grant).state,"unavailable")
        self.assertIsNone(self.session.cursor)
        self.adapter.identity = replace(self.identity,account="other")
        self.assertEqual(self.session.fetch_page(self.grant).state,"unavailable")
        self.assertEqual(len(self.adapter.calls),1)
        self.assertEqual(self.session.health().state,"scope_changed")

    def test_inflight_and_queued_revoke_cancel_restore_and_isolate_unrelated_work(self):
        self.adapter.queue = [self.page(self.event(),next_cursor="page-two")]
        staged = self.session.fetch_page(self.grant)
        self.assertTrue(self.session.checkpoint(self.grant,staged.page,committed=True))
        old = self.session.cursor
        self.current = None
        self.assertEqual(self.session.fetch_page(self.grant,cursor=old).state,"unavailable")
        self.assertIsNone(self.session.cursor)
        self.assertEqual((self.session.health().state,self.session.health().last_good_at),("scope_changed",100))
        self.current = self.grant
        self.assertEqual(self.session.fetch_page(self.grant).state,"unavailable")
        self.assertEqual(len(self.adapter.calls),1)
        independent = Fake(replace(self.identity,resource="unrelated"))
        binding = replace(self.binding,connector="independent",identity=independent.identity)
        grant = replace(self.grant,binding=binding)
        other = ConnectorSession(independent,binding,lambda:grant,lambda:self.now)
        independent.queue=[self.page(identity=independent.identity)]
        self.assertEqual(other.fetch_page(grant).state,"pending")

    def test_cancel_before_fetch_and_after_adapter_without_advancing(self):
        self.assertEqual(self.session.fetch_page(self.grant,cancelled=lambda:True).state,"cancelled")
        self.assertFalse(self.adapter.calls)
        cancel = [False]
        self.adapter.on_fetch = lambda:cancel.__setitem__(0,True)
        self.adapter.queue=[self.page(self.event(),next_cursor="opaque")]
        self.assertEqual(self.session.fetch_page(self.grant,cancelled=lambda:cancel[0]).state,"cancelled")
        self.assertEqual(len(self.adapter.calls),1)
        self.assertIsNone(self.session.cursor)
        self.adapter.on_fetch=self.session.revoke
        self.adapter.queue=[self.page(self.event())]
        self.assertEqual(self.session.fetch_page(self.grant).state,"unavailable")
        self.assertEqual(self.session.health().state,"revoked")
        self.assertEqual(self.session.fetch_page(self.grant).state,"unavailable")
        self.assertEqual(len(self.adapter.calls),2)

    def test_expiry_or_account_switch_at_commit_denies_pending_page(self):
        self.adapter.queue=[self.page(self.event())]
        staged=self.session.fetch_page(self.grant)
        self.adapter.identity = replace(self.identity,account="account-switched")
        self.assertFalse(self.session.checkpoint(self.grant,staged.page,committed=True))
        self.assertIsNone(self.session.health().last_good_at)
        self.assertEqual(self.session.health().state,"scope_changed")
        self.adapter.identity=self.identity
        independent=ConnectorSession(self.adapter,self.binding,lambda:self.current,lambda:self.now)
        self.adapter.queue=[self.page(self.event())]
        staged=independent.fetch_page(self.grant)
        self.now=self.grant.expires_at
        self.assertFalse(independent.checkpoint(self.grant,staged.page,committed=True))
        self.assertEqual(independent.health().state,"scope_changed")

    def test_retry_cooldown_honors_provider_and_never_exposes_errors(self):
        self.adapter.queue=[RateLimited(9),Retryable("SECRET debug token"),Retryable("another"),
                            self.page(self.event())]
        self.assertEqual(self.session.fetch_page(self.grant).retry_at,109)
        self.assertEqual(self.session.fetch_page(self.grant).retry_at,109)
        self.assertEqual(len(self.adapter.calls),1)
        self.now=109
        self.assertEqual(self.session.fetch_page(self.grant).retry_at,113)
        self.now=113
        self.assertEqual(self.session.fetch_page(self.grant).state,"retry_exhausted")
        self.assertNotIn("SECRET",repr(self.session.health()))
        self.assertEqual(self.session.fetch_page(self.grant).state,"retry_exhausted")
        self.assertEqual(len(self.adapter.calls),3)
        self.session.unregister()
        self.assertEqual(self.session.health().state,"unregistered")

    def test_bounds_tombstones_and_cross_provider_id_separation(self):
        self.assertEqual(self.session.fetch_page(self.grant,limit=MAX_PAGE+1).state,"unavailable")
        self.assertFalse(self.adapter.calls)
        self.adapter.queue=[self.page(self.event(),self.event("remote-b"))]
        self.assertEqual(self.session.fetch_page(self.grant,limit=1).state,"unavailable")
        self.adapter.queue=[self.page(self.event(deleted=True))]
        current=self.session.fetch_page(self.grant).page.events[0]
        self.assertEqual((current.state,current.fields),("withdrawn",()))
        other_identity = replace(self.identity,provider="fixture-posthog")
        other_binding = replace(self.binding,identity=other_identity)
        other_grant = replace(self.grant,binding=other_binding)
        other_adapter = Fake(other_identity)
        other_adapter.queue=[self.page(self.event(deleted=True),identity=other_identity)]
        other = ConnectorSession(other_adapter,other_binding,lambda:other_grant,lambda:self.now)
        self.assertNotEqual(current.event_key,other.fetch_page(other_grant).page.events[0].event_key)

    def test_changed_scalar_type_rejects_a_contradictory_duplicate(self):
        one = self.event(fields=(("count", 1),))
        boolean = self.event(fields=(("count", True),))
        self.adapter.queue = [self.page(one, boolean)]
        self.assertEqual(self.session.fetch_page(self.grant).state, "unavailable")
        self.assertIsNone(self.session.cursor)

    def test_stale_queued_callback_cannot_leak_exception_payload(self):
        def cancelled():
            raise RuntimeError("SENSITIVE fixture token")
        self.assertEqual(self.session.fetch_page(self.grant,cancelled=cancelled).state,"cancelled")
        self.assertFalse(self.adapter.calls)
        self.assertNotIn("SENSITIVE",repr(self.session.health()))

    def test_provider_cooldown_beyond_retry_budget_never_retries_early(self):
        self.adapter.queue=[RateLimited(600),self.page(self.event())]
        self.assertEqual(self.session.fetch_page(self.grant).state,"retry_exhausted")
        self.now+=10
        self.assertEqual(self.session.fetch_page(self.grant).state,"retry_exhausted")
        self.assertEqual(len(self.adapter.calls),1)
