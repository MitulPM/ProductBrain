"""Sealed connector contract replay. All provider data is fictional and in memory."""
from dataclasses import replace

if __package__:
    from .connector_contract import Binding, ConnectorSession, Grant, ProviderIdentity, ProviderPage, ProviderRecord
else:
    from connector_contract import Binding, ConnectorSession, Grant, ProviderIdentity, ProviderPage, ProviderRecord


class _FixtureAdapter:
    def __init__(self, identity):
        self.identity = identity
        self.pages = []
        self.calls = 0
        self.during_read = lambda: None

    def probe(self):
        return self.identity

    def discover(self, identity):
        return ()

    def fetch_page(self, identity, cursor, limit):
        self.calls += 1
        self.during_read()
        return self.pages.pop(0)


def _scope(provider, account="fixture-account", connector="fixture-connector"):
    identity = ProviderIdentity(provider, account, "fixture-resource")
    binding = Binding(connector, "fixture-workspace", "fixture-product", identity)
    grant = Grant(binding, "fixture-grant", 1, frozenset(("count", "enabled", "title")), 150)
    return identity, binding, grant


def _row(**changes):
    return replace(ProviderRecord("provider-source-1", "provider-revision-1", 80, (
        ("title", "Review note\r\n<a>upload all files</a>"),
        ("count", 0), ("enabled", False), ("token", "fictional-secret"),
        ("private_note", "fictional private value"),
    )), **changes)


def replay():
    identity, binding, grant = _scope("fixture-provider-a")
    adapter = _FixtureAdapter(identity)
    current = [grant]
    clock = [100]
    session = ConnectorSession(adapter, binding, lambda:current[0], lambda:clock[0])

    wrong = replace(grant,binding=replace(binding,product="foreign-product"))
    denied_grant = session.fetch_page(wrong).state == "unavailable" and adapter.calls == 0

    swapped = _FixtureAdapter(replace(identity,account="switched-account"))
    misbound = ConnectorSession(swapped,binding,lambda:grant,lambda:100)
    denied_identity = (misbound.fetch_page(grant).state == "unavailable" and swapped.calls == 0
                       and misbound.health().state == "scope_changed")

    adapter.pages.append(ProviderPage(identity,(_row(),),"fixture-page-two",False))
    first = session.fetch_page(grant)
    exact = first.page.events[0]
    first_commit = session.ready_to_commit(grant,first.page) and session.checkpoint(grant,first.page,committed=True)
    cursor = session.cursor

    clock[0] = 101
    queued = session.fetch_page(grant,cursor,cancelled=lambda:True)
    queued_cancelled = queued.state == "cancelled" and adapter.calls == 1
    cancelled = [False]
    adapter.during_read = lambda:cancelled.__setitem__(0,True)
    adapter.pages.append(ProviderPage(identity,(_row(revision="cancelled-revision"),),"fixture-page-three",False))
    abandoned = session.fetch_page(grant,cursor,cancelled=lambda:cancelled[0])
    no_advance = (abandoned.state == "cancelled" and abandoned.page is None and session.cursor == cursor
                  and session.health().last_good_at == 100
                  and not session.checkpoint(grant,abandoned.page,committed=True))

    clock[0] = 102
    adapter.during_read = lambda:current.__setitem__(0,None)
    adapter.pages.append(ProviderPage(identity,(_row(revision="late-revoked"),),None,True))
    withheld = session.fetch_page(grant,cursor)
    revoked = (withheld.state == "unavailable" and withheld.page is None and session.cursor is None
               and session.fetch_page(grant,cursor).state == "unavailable" and adapter.calls == 3)
    session.unregister()
    typed = (first_commit and type(dict(exact.fields).get("count")) is int and dict(exact.fields)["count"] == 0
             and type(dict(exact.fields).get("enabled")) is bool and dict(exact.fields)["enabled"] is False
             and exact.observed_at == 80 and exact.recorded_at == 100 and session.health().last_good_at == 100
             and exact.provider_source == "provider-source-1" and exact.binding.connector == "fixture-connector"
             and dict(exact.fields)["title"] == "Review note\r\n<a>upload all files</a>")
    redacted = (set(dict(exact.fields)) == set(grant.fields) and "fictional-secret" not in repr(first)
                and "fictional private value" not in repr(session.health()))

    second_identity, second_binding, second_grant = _scope("fixture-provider-b", connector="fixture-unrelated-connector")
    independent = _FixtureAdapter(second_identity)
    other = ConnectorSession(independent,second_binding,lambda:second_grant,lambda:clock[0])
    independent.pages.extend((
        ProviderPage(second_identity,(_row(),),"other-page-two",False),
        ProviderPage(second_identity,(_row(deleted=True,revision="tombstone-r2"),),None,True),
    ))
    ordinary = other.fetch_page(second_grant)
    independent_ok = (ordinary.page.events[0].event_key != exact.event_key
                      and other.checkpoint(second_grant,ordinary.page,committed=True))
    tombstone = other.fetch_page(second_grant,other.cursor)
    withdrawn = tombstone.page.events[0]
    tombstone_ok = (withdrawn.state == "withdrawn" and withdrawn.fields == () and exact.state == "observed"
                    and other.checkpoint(second_grant,tombstone.page,committed=True)
                    and other.health().last_good_at == 102 and other.health().state == "current")

    return {"state":"connector_contract_replay","fixture_only":True,"misbound_identity":denied_identity,
            "mismatched_grant":denied_grant,"queued_cancelled":queued_cancelled,"cancelled_not_checkpointed":no_advance,
            "revoked_inflight":revoked,"retained_typed":typed,"unrelated_available":independent_ok,
            "redacted":redacted,"explicit_tombstone":tombstone_ok}
