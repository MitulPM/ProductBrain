from dataclasses import replace
import unittest

from engine.python.source_coverage import Input, Source, changed_dependents, coverage


class CoverageTests(unittest.TestCase):
    def test_disconnect_and_reconnect_only_changes_affected_projection(self):
        a,b = Source("p","a","v1","connected",100),Source("p","b","v9","connected",100)
        a2 = replace(a,revision="v2",checked_at=115)
        offline = replace(a,state="revoked")
        access = {"a","b"}
        expected = {"invites":{"a"},"billing":{"b"}}
        verified = (Input("p","invites","a","v1",100,("Check older invitations.",)),
                    Input("p","billing","b","v9",100,("Confirm tax treatment.",)))
        def view(sources, projections=verified, allowed=access, enabled=True):
            return coverage("p",allowed,expected,sources,projections,now=120,fresh_for=30,enabled=enabled)
        healthy = view((a,b))
        disconnected = view((offline,b))
        self.assertEqual(disconnected["objects"][0],healthy["objects"][0])
        self.assertEqual(disconnected["objects"][1]["inputs"],[{"source":"a","state":"revoked"}])
        reconnected = view((a2,b))
        self.assertEqual(reconnected["objects"][1]["inputs"],[{"source":"a","state":"stale"}])
        self.assertEqual(changed_dependents("p",access,expected,(offline,b),(a2,b)),(("invites","a"),))
        self.assertEqual(changed_dependents("other",access,expected,(offline,b),(a2,b)),())
        refreshed = view((a2,b),(replace(verified[0],revision="v2",verified_at=115), verified[1]))
        self.assertEqual(refreshed["objects"][1]["inputs"][0]["state"],"verified")
        self.assertEqual(refreshed["objects"][0],healthy["objects"][0])
        self.assertEqual(view((a2,b),allowed=set()), {"state":"no_visible_sources","objects":[],"timestamps":[]})
        self.assertEqual(view((a2,b),enabled=False), {"state":"timestamps_only","objects":[],
                         "timestamps":[{"source":"a","last_verified":115},{"source":"b","last_verified":100}]})
        stale = view((a,replace(b,checked_at=20)))
        self.assertEqual(stale["objects"][0]["inputs"][0]["state"],"stale")

    def test_fixture_shows_partial_and_never_reveals_an_unseen_object(self):
        from engine.python.coverage_fixture import exercise
        outcome = exercise()
        self.assertEqual(outcome.pop("state"),"coverage_fixture")
        self.assertTrue(all(outcome.values()),outcome)
