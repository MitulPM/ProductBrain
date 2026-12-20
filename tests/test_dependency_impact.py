from contextlib import closing
from dataclasses import replace
import json
import sqlite3
import unittest

from engine.python.dependency_impact import Limits, trace
from engine.python.dependency_impact_fixture import BILL, MAY, PRODUCT, ROOT, exercise, seeded
from engine.python.scoped_relations import Endpoint


class DependencyImpact(unittest.TestCase):
    def test_exact_downstream_evidence_and_omitted_scope(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            relations, history, evidence, query = seeded(db)
            result = trace(relations, history, evidence, query, ROOT, limits=Limits(depth=3))
            self.assertEqual([path["node"]["identity"] for path in result["paths"]], ["seat-rule", "billing-rule"])
            billing = result["paths"][-1]
            self.assertEqual(billing["classification"], "downstream_candidate")
            self.assertEqual(billing["length"], 2)
            self.assertEqual([(hop["source"]["identity"], hop["target"]["identity"]) for hop in billing["hops"]],
                             [("seat-rule", "guest-access"), ("billing-rule", "seat-rule")])
            self.assertTrue(all(hop["reference"].endswith("#text") for hop in billing["hops"]))
            self.assertTrue(result["cycle"])
            self.assertTrue(result["partial"])
            self.assertIn("exact_evidence_unavailable", [row["reason"] for row in result["omitted_frontier"]])
            encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(len(encoded.encode()), result["payload_bytes"])
            for disallowed in ("cancel-prejudice","internal-policy","may-policy","known-late","missing-proof",
                               "already-expired","private-limit","foreign-impact","Verified fixture relationship"):
                self.assertNotIn(disallowed, encoded)

    def test_budgets_cannot_be_used_as_no_impact_and_direct_mode_no_transitive(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            relations, history, evidence, query = seeded(db)
            run = lambda **kw: trace(relations, history, evidence, query, ROOT, **kw)
            tight = run(limits=Limits(width=1, edges=1, evidence_bytes=1))
            self.assertFalse(tight["paths"])
            self.assertTrue(tight["partial"])
            self.assertEqual(tight["edges_examined"], 1)
            self.assertTrue(tight["omitted_frontier"])
            direct = run(inferred_enabled=False)
            self.assertEqual(direct["state"], "direct_only")
            self.assertEqual([row["edge"] for row in direct["direct_relations"]],
                             ["seat-depends-on-guest", "unrelated-cancellation"])
            self.assertFalse(direct["paths"])
            limited = run(limits=Limits(payload_bytes=2048))
            self.assertLessEqual(limited["payload_bytes"], 2048)

    def test_snapshot_generation_known_and_effective_time_independently(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            relations, history, evidence, query = seeded(db)
            get = lambda q, start=ROOT: trace(relations, history, evidence, q, start)
            self.assertEqual(get(replace(query, graph_snapshot=1)), {"state":"stale","refresh_required":True})
            later_known = get(replace(query, known_at=MAY))
            self.assertIn("known-late", [path["node"]["identity"] for path in later_known["paths"]])
            self.assertNotIn("temporary-revisit", [path["node"]["identity"] for path in later_known["paths"]])
            later_effective = get(replace(query, effective_at=MAY))
            self.assertIn("temporary-revisit", [path["node"]["identity"] for path in later_effective["paths"]])
            self.assertNotIn("known-late", [path["node"]["identity"] for path in later_effective["paths"]])
            upstream = get(replace(query, direction="upstream"), BILL)
            self.assertEqual(upstream["paths"][-1]["classification"], "upstream_candidate")
            self.assertEqual(upstream["paths"][-1]["node"]["identity"], "guest-access")
            self.assertEqual(get(replace(query, applicability="may")), {"state":"unavailable"})

    def test_large_hub_stays_bounded_and_generation_change_never_mixes(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            relations, history, evidence, query = seeded(db)
            new_node = None
            for i in range(200):
                new_node = Endpoint(f"new-hub-{i}", "r1")
                relations.node(PRODUCT, new_node, "pilot", "april")
                relations.link(PRODUCT, f"hub-edge-{i}", new_node, ROOT, "DEPENDS_ON", "f" * 32 + "#text")
            before = trace(relations, history, evidence, query, ROOT, limits=Limits(width=3, edges=4))
            self.assertTrue(before["partial"])
            self.assertLessEqual(before["edges_examined"], 4)
            self.assertEqual(before, trace(relations, history, evidence, query, ROOT, limits=Limits(width=3, edges=4)))

            class ChangedEvidence:
                byte_length = evidence.byte_length
                updated = False

                def passage(self, *args):
                    if not self.updated:
                        self.updated = True
                        relations.link(PRODUCT, "changed-during-trace", new_node, ROOT, "DEPENDS_ON", "f" * 32 + "#text")
                    return evidence.passage(*args)

            changed = trace(relations, history, ChangedEvidence(), query, ROOT)
            self.assertEqual(changed, {"state":"stale","refresh_required":True})

    def test_disposable_fixture_reports_real_counters(self):
        result = exercise()
        self.assertEqual(result["positive_candidates"], ["seat-rule", "billing-rule"])
        self.assertEqual(result["two_hops"], 2)
        self.assertEqual(result["direct_count"], 2)
        self.assertTrue(all(result[x] for x in ("cycle","stable","bounded","direct_only","stale_refused")))
        self.assertGreater(result["evidence_bytes"], 0)
