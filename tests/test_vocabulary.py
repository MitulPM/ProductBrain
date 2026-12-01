"""The internal vocabulary must preserve the public v1 contract."""

import json
import tempfile
import unittest
from pathlib import Path

from productbrain import proposals, vocabulary, workbench
from productbrain.store import Store

from test_proposals import bundle

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "contracts/graph-proposal.schema.json"
SKILL_SCHEMA = ROOT / "skills/productbrain-graph/references/graph-proposal.schema.json"


class VocabularyTests(unittest.TestCase):
    def test_published_values_and_metadata(self):
        self.assertEqual(SCHEMA.read_bytes(), SKILL_SCHEMA.read_bytes())
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schema_version"]["const"], "1.0")
        defs = schema["$defs"]
        for kind, entries, runtime, count in (
            ("entity", vocabulary.ENTITIES, proposals.ENTITY_TYPES, 27),
            ("relation", vocabulary.PREDICATES, proposals.RELATION_TYPES, 14),
        ):
            with self.subTest(kind=kind):
                ids = {entry.id for entry in entries}
                self.assertEqual(len(entries), count)
                self.assertEqual(len(ids), count)
                self.assertEqual(ids, runtime)
                self.assertEqual(ids, set(defs[kind]["properties"]["type"]["enum"]))
                for entry in entries:
                    self.assertTrue(entry.label and entry.example and entry.compatibility)
        for category, kind, key in (("entities", "entity", "review_status"),
                                    ("claims", "claim", "epistemic_status"),
                                    ("relations", "relation", "epistemic_status")):
            self.assertEqual(proposals.STATUSES[category], set(defs[kind]["properties"][key]["enum"]))
        self.assertEqual({e.family for e in vocabulary.ENTITIES}, {
            "strategic_intent", "customer_understanding", "product_reasoning",
            "evidence", "interventions", "results", "operational_context",
        })
        self.assertTrue(all(e.definition and e.usage and e.distinction for e in vocabulary.ENTITIES))
        self.assertTrue(all(p.description and p.direction for p in vocabulary.PREDICATES))
        aliases = [alias.casefold() for e in vocabulary.ENTITIES for alias in e.aliases]
        self.assertEqual(len(aliases), len(set(aliases)))
        self.assertFalse(proposals.ENTITY_TYPES.intersection(aliases))

    def test_validator_accepts_every_exact_v1_value(self):
        for entry in vocabulary.ENTITIES:
            with self.subTest(entity=entry.id):
                candidate = bundle()
                candidate["relations"] = []
                candidate["entities"][0]["type"] = entry.id
                result = proposals.validate(candidate)
                self.assertEqual(result["status"], "ok", result)
        for entry in vocabulary.PREDICATES:
            with self.subTest(predicate=entry.id):
                candidate = bundle()
                candidate["relations"][0]["type"] = entry.id
                result = proposals.validate(candidate)
                self.assertEqual(result["status"], "ok", result)

    def test_metadata_aliases_and_future_values_are_rejected(self):
        aliases = [alias for entity in vocabulary.ENTITIES for alias in entity.aliases]
        for value in [*aliases, "Decision", "event", "constraint", "cohort", "decision-custom"]:
            with self.subTest(entity=value):
                candidate = bundle()
                candidate["relations"] = []
                candidate["entities"][0]["type"] = value
                self.assertEqual(proposals.validate(candidate)["status"], "error")
        for value in ["tests", "TESTS", "supports", "DEPENDS", "CUSTOM_SIGNAL"]:
            with self.subTest(predicate=value):
                candidate = bundle()
                candidate["relations"][0]["type"] = value
                self.assertEqual(proposals.validate(candidate)["status"], "error")

    def test_explicit_type_and_review_status_survive_identifier_prefixes(self):
        candidate = bundle()
        candidate["entities"] = [candidate["entities"][0]]
        candidate["entities"][0].update(id="decision-accepted-example", type="feature",
                                        review_status="agent_proposed")
        candidate["claims"] = []
        candidate["relations"] = []
        self.assertEqual(proposals.validate(candidate)["status"], "ok")
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "vocabulary.sqlite3")
            self.assertEqual(store.history(), [])
            self.assertEqual(proposals.preview(store, candidate)["status"], "ok")
            self.assertEqual(store.history(), [])
            self.assertEqual(proposals.review(store, candidate)["status"], "ok")
            row, = store.history()
            self.assertEqual(row["provenance"]["entity_type"], "feature")
            self.assertEqual(row["provenance"]["epistemic_status"], "agent_proposed")
            self.assertEqual(row["provenance"]["review_status"], "accepted")
            node, = workbench.graph(store, {})["nodes"]
            self.assertEqual(node["type"], "feature")
            self.assertEqual(workbench.timeline(store, {})["events"], [])

    def test_legacy_import_retains_non_proposal_values(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "legacy.sqlite3")
            result = store.ingest([{
                "id": "demo", "title": "Legacy", "kind": "note", "synthetic": True,
                "date": "2026-01-01", "text": "Fictional legacy evidence.",
                "entities": {"decision-one": "First", "feature-two": "Second"},
                "edges": [{"from": "decision-one", "to": "feature-two", "type": "CUSTOM_SIGNAL"}],
                "state": "legacy custom state",
            }])
            self.assertEqual(result["status"], "ok")
            graph = workbench.graph(store, {})
            self.assertEqual({n["type"] for n in graph["nodes"]}, {"entity"})
            self.assertEqual(graph["edges"][0]["type"], "CUSTOM_SIGNAL")
            self.assertEqual(workbench.timeline(store, {})["events"][0]["state"], "legacy custom state")
