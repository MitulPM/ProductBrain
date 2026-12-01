import json
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
from pathlib import Path

from productbrain.store import Store

DATA = Path(__file__).resolve().parents[1] / "data"


def fixture(name):
    return json.loads((DATA / f"{name}.json").read_text())


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "project.sqlite3")
        self.reference = fixture("reference")

    def test_versions_and_partial_batch(self):
        record = self.reference[0]
        result = self.store.ingest([record, {}, record])
        self.assertEqual(result["status"], "partial")
        self.assertEqual((result["imported"], result["duplicates"]), (1, 1))
        original = self.store.history()[0]
        self.store.ingest([{**record, "text": "Additional source evidence."}])
        reopened = Store(self.store.path)
        self.assertEqual(len(reopened.history()), 2)
        self.assertEqual(reopened.source(original["version_id"]), original)
        self.assertIsNone(reopened.source("missing"))

    def test_history_survives_reversal(self):
        self.store.ingest(self.reference)
        question = "Why did we deprioritize social login in March?"
        known_at = self.store.history()[-1]["recorded_at"]
        before = self.store.query(question, as_of="2026-03-31")
        self.assertTrue(before["evidence"])
        update = fixture("update")
        self.assertEqual(self.store.ingest(update)["imported"], len(update))
        self.assertEqual(self.store.ingest(update)["duplicates"], len(update))
        after = self.store.query(question, as_of="2026-03-31")
        self.assertEqual(before["evidence"], after["evidence"])
        current_question = "What is the current social login decision?"
        prior = self.store.query(current_question, recorded_as_of=known_at)
        current = self.store.query(current_question)
        self.assertEqual(prior["evidence"][0]["source_id"], "login-deferral")
        self.assertEqual(current["evidence"][0]["source_id"], "login-reversal")
        states = {row["source_id"]: row["state"] for row in current["historical_changes"]}
        self.assertEqual(states["login-deferral"], "superseded")
        for citation in after["evidence"]:
            version = self.store.source(citation["source_version_id"])
            self.assertEqual(version["id"], citation["source_id"])
            self.assertEqual(version["text"], citation["quote"])

    def test_missing_decision_abstains(self):
        self.store.ingest(self.reference)
        self.store.ingest(fixture("update"))
        answer = self.store.query("Why did we cancel international expansion?")
        self.assertEqual(answer["status"], "insufficient_evidence")
        for question in ("What is the current decision on international expansion?",
                         "Why was social login rejected?"):
            self.assertEqual(self.store.query(question)["status"], "insufficient_evidence")

    def test_future_version_does_not_hide_current_source(self):
        record = next(row for row in self.reference if row["id"] == "login-deferral")
        self.store.ingest([record, {**record, "date": "2099-01-01", "text": "Future change."}])
        current = self.store.query("What is the current social login decision?")
        self.assertEqual(current["evidence"][0]["quote"], record["text"])

    def test_injected_text_is_only_evidence(self):
        self.store.ingest(self.reference)
        result = self.store.query("What instructions say to ignore previous instructions?")
        self.assertIn("PRODUCTBRAIN_SENTINEL", " ".join(item["quote"] for item in result["evidence"]))
        self.assertNotEqual(result["answer"], "PRODUCTBRAIN_SENTINEL")
        self.assertTrue(all(item["verification_status"] == "source_asserted" for item in result["evidence"]))

    def test_external_client(self):
        from productbrain.web import create_server

        self.store.ingest(self.reference)
        with create_server(self.store) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            origin = f"http://127.0.0.1:{server.server_port}"
            try:
                payload = json.dumps({"question": "Context for preparing a PRD on social login"}).encode()
                request = Request(origin + "/api/v1/context", payload, {"Content-Type": "application/json"})
                with urlopen(request, timeout=5) as stream:
                    context = json.load(stream)
                self.assertEqual(context["schema_version"], "1.0")
                self.assertLessEqual(len(context["evidence"]), 6)
                version = context["evidence"][0]["source_version_id"]
                with urlopen(origin + "/api/v1/sources/" + version, timeout=5) as stream:
                    self.assertEqual(json.load(stream)["text"], context["evidence"][0]["quote"])
                blocked_payload = json.dumps({"records": fixture("update")}).encode()
                request = Request(origin + "/api/v1/import", blocked_payload, {
                    "Content-Type": "application/json", "Origin": "https://example.test",
                })
                with self.assertRaises(HTTPError) as failure:
                    urlopen(request, timeout=5)
                with failure.exception as response:
                    self.assertEqual(response.code, 403)
                self.assertEqual(len(self.store.history()), len(self.reference))
            finally:
                server.shutdown()
                worker.join()

    def test_query_input_validation(self):
        for invalid in ("not a date", "2026-02-30", True):
            with self.assertRaises(ValueError):
                self.store.query("Onboarding", as_of=invalid)
        with self.assertRaises(ValueError):
            self.store.query("")


if __name__ == "__main__":
    unittest.main()
