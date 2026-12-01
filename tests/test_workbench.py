import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from productbrain.proposals import review
from productbrain.store import Store
from productbrain.workbench import graph, timeline
from scripts.prepare_agent_demo import prepare
from scripts.prepare_ui_stress import records


def mixed_graph(store):
    proposal = prepare(Path("data/agent-demo").resolve())
    lines = [
        "The synthetic experiment tested weekly reminders with administrators.",
        "A synthetic observation recorded how administrators used reminder controls.",
    ]
    snapshot = "\n".join(lines)
    proposal["scope"]["allowed_paths"].append("typed.md")
    proposal["sources"].append({
        "id": "typed", "relative_path": "typed.md", "content": snapshot,
        "sha256": hashlib.sha256(snapshot.encode()).hexdigest(), "source_kind": "report",
        "effective_at": "2026-06-15", "synthetic": True,
    })
    for index, kind in enumerate(("experiment", "observation")):
        proposal["entities"].append({
            "id": "fixture-" + kind, "type": kind, "name": lines[index],
            "evidence": [{"source_id": "typed", "start_line": index + 1,
                          "end_line": index + 1, "quote": lines[index]}],
        })
    receipt = review(store, proposal)
    if receipt["status"] != "ok":
        raise AssertionError(receipt)
    store.ingest([{
        "id": "generic-fixture", "title": "Unstructured legacy decision", "kind": "decision",
        "date": "2026-02-01", "text": "The decision mentions an unspecified legacy marker.",
        "entities": {"legacy-decision-marker": "Legacy marker"}, "edges": [], "synthetic": True,
    }])


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite3")

    def test_empty_and_dense_graph(self):
        self.assertEqual(graph(self.store, {})["nodes"], [])
        self.assertEqual(timeline(self.store, {})["events"], [])
        self.assertEqual(self.store.ingest(list(records()))["imported"], 100)
        view = graph(self.store, {})
        self.assertEqual((view["total_nodes"], view["total_edges"]), (300, 500))
        self.assertEqual(len(view["nodes"]), 24)
        self.assertTrue(view["has_more"])
        self.assertEqual(len(view["components"]), 10)
        next_page = graph(self.store, {"offset": "24"})
        self.assertFalse({item["id"] for item in view["nodes"]} & {item["id"] for item in next_page["nodes"]})
        focused = graph(self.store, {"focus": view["nodes"][0]["id"], "hops": "2"})
        ids = {item["id"] for item in focused["nodes"]}
        for edge in focused["edges"]:
            self.assertIn(edge["source_id"], ids)
            self.assertIn(edge["target_id"], ids)
            self.assertIsNotNone(self.store.source(edge["evidence_refs"][0]["version_id"]))
        self.assertEqual(len(timeline(self.store, {})["events"]), 30)
        self.assertEqual(graph(self.store, {"q": "missing"})["total_nodes"], 0)
        first = view["nodes"][0]
        self.assertEqual(graph(self.store, {"q": first["label"]})["total_nodes"], 1)
        neighborhood = graph(self.store, {"q": first["label"], "focus": first["id"]})
        self.assertGreater(neighborhood["total_edges"], 0)

    def test_reference_cutoffs_and_versions(self):
        self.store.ingest(json.loads(Path("data/reference.json").read_text()))
        t1 = timeline(self.store, {"as_of": "2026-03-31"})
        self.assertEqual(len(t1["events"]), 2)
        self.store.ingest(json.loads(Path("data/update.json").read_text()))
        self.assertEqual(timeline(self.store, {"as_of": "2026-03-31"}), t1)
        later = timeline(self.store, {})
        self.assertTrue(any(row["lifecycle"] == "superseded" for row in later["events"]))
        self.assertFalse(timeline(self.store, {"recorded_as_of": "2000-01-01"})["events"])
        for invalid in ({"limit": "-1"}, {"offset": "NaN"}, {"as_of": "2026-02-30"}):
            with self.assertRaises(ValueError):
                graph(self.store, invalid)

    def test_reviewed_proposal_relations_and_unknown_date(self):
        proposal = prepare(Path("data/agent-demo").resolve())
        line = "No effective date was recorded for this decision."
        proposal["scope"]["allowed_paths"].append("unknown.md")
        proposal["sources"].append({"id": "unknown", "relative_path": "unknown.md", "content": line,
                                    "sha256": hashlib.sha256(line.encode()).hexdigest(),
                                    "source_kind": "decision", "synthetic": True})
        proposal["entities"].append({"id": "unknown-decision", "type": "decision", "name": "Undated decision",
                                      "evidence": [{"source_id": "unknown", "start_line": 1, "end_line": 1, "quote": line}]})
        self.assertEqual(review(self.store, proposal)["status"], "ok")
        all_edges = graph(self.store, {"limit": "100"})["edges"]
        self.assertTrue({"CONTRADICTS", "SUPERSEDES"} <= {edge["type"] for edge in all_edges})
        self.assertTrue(any(edge["review_status"] == "inferred" for edge in all_edges))
        current = timeline(self.store, {})["events"]
        self.assertTrue(any(event["lifecycle"] == "unknown" for event in current))
        march = timeline(self.store, {"as_of": "2026-03-31"})["events"]
        self.assertFalse(any(event["lifecycle"] == "superseded" for event in march))
        self.assertTrue(any(item["edge"]["type"] == "SUPERSEDES" for event in current for item in event["related"]))
        self.assertFalse(any(item["edge"]["type"] == "SUPERSEDES" for event in march for item in event["related"]))

    def test_graph_uses_only_explicit_entity_types(self):
        mixed_graph(self.store)
        current = graph(self.store, {"limit": "100"})
        by_id = {node["id"]: node for node in current["nodes"]}
        self.assertEqual(by_id["legacy-decision-marker"]["type"], "entity")
        self.assertTrue({"entity", "decision", "experiment", "observation"} <= set(current["facets"]["types"]))
        experiment = next(node for node in by_id.values() if node["type"] == "experiment")
        reference = experiment["source_refs"][0]
        self.assertEqual(reference["span_id"], "text")
        self.assertEqual(self.store.source(reference["version_id"])["text"], experiment["label"])
        self.assertFalse(any(experiment["id"] in (edge["source_id"], edge["target_id"]) for edge in current["edges"]))
        self.assertIn("inferred", current["facets"]["statuses"])
        supersession = next(edge for edge in current["edges"] if edge["type"] == "SUPERSEDES")
        self.assertIn("June", by_id[supersession["source_id"]]["label"])
        self.assertIn("March", by_id[supersession["target_id"]]["label"])
        earlier = graph(self.store, {"as_of": "2026-03-31", "limit": "100"})
        self.assertNotIn("experiment", earlier["facets"]["types"])
        self.assertNotIn("SUPERSEDES", earlier["facets"]["relationships"])

    def test_timeline_separates_current_and_previous_versions(self):
        decision = next(row for row in records() if row["kind"] == "decision" and row["date"])
        self.store.ingest([{**decision, "state": "approved"}])
        first = self.store.history()[0]
        self.store.ingest([{**decision, "state": "deferred"}])
        lifecycle = {event["state"]: event["lifecycle"] for event in timeline(self.store, {})["events"]}
        self.assertEqual(lifecycle, {"approved": "previous", "deferred": "current"})
        self.assertEqual(self.store.source(first["version_id"])["state"], "approved")
