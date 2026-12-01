"""Standalone v2 interchange, schema parity and v1 isolation."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from productbrain import proposal_v2, proposals
from productbrain.proposal_contract import MAX_BYTES, MAX_DIAGNOSTICS, MAX_SOURCE_BYTES, schema_v2
from productbrain.store import Store
from productbrain.web import create_server

from test_proposals import bundle

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


def sample(name="minimal"):
    return json.loads((CONTRACTS / "examples" / f"proposal-v2-{name}.json").read_bytes())


def validate(document):
    return proposal_v2.validate(json.dumps(document, ensure_ascii=False).encode("utf-8"))


def codes(result):
    return {diagnostic["code"] for diagnostic in result["diagnostics"]}


class ProposalV2Tests(unittest.TestCase):
    def test_generated_schema_examples_and_dependency_closure(self):
        expected = json.dumps(schema_v2(), ensure_ascii=False, indent=2) + "\n"
        schema_file = CONTRACTS / "graph-proposal-v2.schema.json"
        self.assertEqual(schema_file.read_text(encoding="utf-8"), expected)
        for name, status in [("minimal", "valid"), ("comprehensive", "valid"),
                             ("incremental", "requires_workspace_verification"), ("invalid-quote", "invalid")]:
            with self.subTest(example=name):
                path = CONTRACTS / "examples" / f"proposal-v2-{name}.json"
                result = proposal_v2.validate(path.read_bytes())
                self.assertEqual(result["status"], status, result)
        result = validate(sample("comprehensive"))
        self.assertEqual(result["dependencies"]["evidence-D028"], ["source-D028"])
        self.assertEqual(result["dependencies"]["relation-replacement"],
                         ["entity-delegated-review", "entity-manual-review", "entity-operators", "evidence-D028"])
        self.assertEqual(result["dependencies"]["change-delegated-v2"],
                         ["change-delegated-v1", "entity-delegated-review", "entity-operators", "evidence-D028"])
        self.assertIn("EVIDENCE_QUOTE_MISMATCH", codes(validate(sample("invalid-quote"))))

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "optional independent schema verifier")
    def test_standard_schema_and_structural_validation_agree(self):
        from jsonschema import Draft202012Validator

        schema = json.loads((CONTRACTS / "graph-proposal-v2.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        independent = Draft202012Validator(schema)
        documents = [sample(name) for name in ("minimal", "comprehensive", "incremental", "invalid-quote")]
        for field, value in [("item_id", "invalid\n"), ("name", "  "), ("approved", True)]:
            malformed = sample()
            malformed["entities"][0][field] = value
            documents.append(malformed)
        for document in documents:
            with self.subTest(proposal=document["proposal_id"]):
                self.assertEqual(independent.is_valid(document),
                                 "INVALID_SHAPE" not in codes(validate(document)))

    def test_identity_category_and_workspace_boundaries(self):
        doc = sample("incremental")
        result = validate(doc)
        self.assertEqual(codes(result), {"WORKSPACE_BASE_REVISION", "WORKSPACE_REFERENCE"})
        doc["entity_revisions"][0]["entity"]["product_id"] = "other"
        self.assertIn("PRODUCT_BOUNDARY", codes(validate(doc)))

        doc = sample()
        original = doc["entities"][0]
        doc["entities"].append(copy.deepcopy(original))
        self.assertIn("DUPLICATE_ITEM", codes(validate(doc)))
        doc["entities"][1]["item_id"] = "different-item"
        self.assertIn("DUPLICATE_IDENTITY", codes(validate(doc)))
        doc = sample("comprehensive")
        doc["claims"][0]["subject"]["id"] = "source-D006"
        self.assertIn("INVALID_REFERENCE", codes(validate(doc)))
        doc["claims"][0]["subject"]["id"] = "missing"
        self.assertIn("INVALID_REFERENCE", codes(validate(doc)))

    def test_typed_fields_scope_time_and_prohibited_authority(self):
        mutations = [
            ("INVALID_SHAPE", lambda r: r.update(attributes={"undefined": "x"})),
            ("INVALID_SHAPE", lambda r: r.update(lifecycle="running")),
            ("INVALID_SHAPE", lambda r: r.update(applicability={"state": "universal", "include": {"platform": ["web"]}})),
            ("INVALID_TIME", lambda r: r.update(effective={"precision": "day", "start": "2024-02-30", "end": "open"})),
            ("INVALID_TIME", lambda r: r.update(effective={"precision": "day", "start": "2024-07-15", "end": "2024-07-14"})),
            ("INVALID_TIME", lambda r: r.update(effective={"precision": "day", "start": "2024-07-15T00:00:00Z", "end": "open"})),
            ("INVALID_SHAPE", lambda r: r.update(system_recorded_at="2024-04-01")),
            ("INVALID_SHAPE", lambda r: r.update(approval_token="fake")),
            ("ENTITY_TYPE_MISMATCH", lambda r: r.update(entity_type="opportunity", attributes={})),
        ]
        for expected, mutate in mutations:
            with self.subTest(expected=expected):
                document = sample("comprehensive")
                mutate(document["entity_revisions"][0])
                self.assertIn(expected, codes(validate(document)))
        document = sample("comprehensive")
        document["entity_revisions"][0]["applicability"] = None
        self.assertEqual(validate(document)["status"], "valid")
        document["entity_revisions"][0]["applicability"] = {"state": "unspecified"}
        self.assertEqual(validate(document)["status"], "valid")
        document["entity_revisions"][0]["applicability"] = {"state": "universal"}
        self.assertEqual(validate(document)["status"], "valid")
        document["entities"][0]["type"] = "cohort"
        self.assertIn("INVALID_SHAPE", codes(validate(document)))

    def test_canonical_relationship_revision_and_lineage_checks(self):
        document = sample("comprehensive")
        document["relations"][0]["subject"] = {"kind": "local", "id": "entity-operators"}
        self.assertEqual(validate(document)["status"], "invalid")
        document = sample("comprehensive")
        document["relations"][0]["predicate"] = "TESTS"
        self.assertIn("INVALID_SHAPE", codes(validate(document)))
        document = sample("comprehensive")
        document["relations"][0]["epistemic_status"] = "inferred"
        self.assertIn("SUPERSESSION_BASIS", codes(validate(document)))
        document = sample("comprehensive")
        document["entity_revisions"][1]["previous"] = {"kind": "local", "id": "change-delegated-v2"}
        self.assertIn("REVISION_CYCLE", codes(validate(document)))
        document = sample("comprehensive")
        document["lineage"][0].pop("basis")
        self.assertEqual(validate(document)["status"], "invalid")
        document = sample("comprehensive")
        audit = next(row for row in document["sources"] if row["version_id"] == "D041")
        audit["previous"] = {"kind": "local", "id": audit["item_id"]}
        self.assertIn("REVISION_CYCLE", codes(validate(document)))

    def test_evidence_integrity_paths_duplicate_passages_and_legacy_locator(self):
        doc = sample()
        doc["sources"][0]["content"] += "changed\n"
        self.assertIn("SOURCE_HASH_MISMATCH", codes(validate(doc)))
        doc = sample()
        doc["sources"][0]["relative_path"] = "development/sources/../private.md"
        self.assertIn("SOURCE_PATH", codes(validate(doc)))
        doc = sample()
        doc["evidence_references"][0]["locator"]["end_line"] = 999
        self.assertIn("EVIDENCE_LOCATOR", codes(validate(doc)))
        doc = sample()
        duplicate = copy.deepcopy(doc["evidence_references"][0])
        duplicate.update(item_id="different", quote="conflicting")
        doc["evidence_references"].append(duplicate)
        result = validate(doc)
        self.assertIn("DUPLICATE_PASSAGE", codes(result))
        self.assertEqual(result, validate(doc))
        doc = sample()
        item = doc["evidence_references"][0]
        item["source"] = {"kind": "workspace", "id": "legacy-version", "source_id": "agent-span:original",
                          "product_id": "relay"}
        item["locator"] = {"kind": "$.text"}
        doc.pop("sources")
        self.assertEqual(validate(doc)["status"], "requires_workspace_verification")

    def test_bounded_parser_limits_and_sanitized_diagnostics(self):
        self.assertIn("PAYLOAD_LIMIT", codes(proposal_v2.validate(b" " * (MAX_BYTES + 1))))
        self.assertIn("UNSUPPORTED_VERSION", codes(validate({"schema_version": "3.0"})))
        self.assertIn("INVALID_JSON", codes(proposal_v2.validate(b'{"schema_version":"2.0","x":1,"x":2}')))
        depth = sample()
        depth["unexpected"] = nested = []
        for _ in range(20):
            nested.append([])
            nested = nested[0]
        self.assertIn("STRUCTURAL_LIMIT", codes(validate(depth)))
        doc = sample()
        doc["sources"][0]["content"] = "é" * (MAX_SOURCE_BYTES // 2 + 1)
        self.assertIn("SOURCE_LIMIT", codes(validate(doc)))
        doc = sample()
        original_source = doc["sources"][0]
        doc["sources"] += [dict(original_source, item_id=f"more-{i}", version_id=f"extra-{i}",
                                content="a" * MAX_SOURCE_BYTES) for i in range(20)]
        self.assertIn("SOURCE_TOTAL_LIMIT", codes(validate(doc)))
        doc = sample()
        doc["entities"] = doc["entities"] * 101
        self.assertIn("INVALID_SHAPE", codes(validate(doc)))
        doc = sample()
        doc["entities"] = [dict(doc["entities"][0], item_id=f"item-{i}", entity_id=f"entity-{i}",
                                evidence=["unknown-evidence"]) for i in range(70)]
        result = validate(doc)
        self.assertEqual(len(result["diagnostics"]), MAX_DIAGNOSTICS)
        self.assertIn("DIAGNOSTICS_LIMIT", codes(result))

    def test_v1_dispatch_and_production_mutation_rejection(self):
        golden = bundle()
        self.assertEqual(validate(golden), proposals.validate(golden))
        golden["entities"][0]["type"] = "cohort"
        self.assertEqual(validate(golden), proposals.validate(golden))
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "disposable.sqlite3"
            store = Store(database)
            before = database.read_bytes()
            rejected = sample("comprehensive")
            self.assertEqual(proposals.preview(store, rejected)["status"], "error")
            self.assertEqual(proposals.review(store, rejected)["status"], "error")
            self.assertEqual(database.read_bytes(), before)
            path = CONTRACTS / "examples/proposal-v2-comprehensive.json"
            cli = subprocess.run([sys.executable, "-m", "productbrain", "--db", str(database),
                                  "graph", "apply", str(path), "--approve-all"], capture_output=True)
            self.assertNotEqual(cli.returncode, 0)
            self.assertEqual(json.loads(cli.stdout)["status"], "error")
            server = create_server(store, 0)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/api/v4/proposals/apply",
                    data=json.dumps({"proposal": rejected, "accepted_ids": ["entity-operators"]}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(HTTPError) as failed:
                    urlopen(request, timeout=5)
                self.assertEqual(failed.exception.code, 422)
                failed.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
            self.assertEqual(store.history(), [])
            self.assertEqual(database.read_bytes(), before)
