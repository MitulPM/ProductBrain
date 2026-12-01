import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from productbrain.store import Store
from productbrain.web import create_server


class V4ContractTests(unittest.TestCase):
    def test_evidence_typed_errors_and_compatible_routes(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {
            "PRODUCTBRAIN_OPENAI_API_KEY": "", "PRODUCTBRAIN_OPENAI_MODEL": "",
            "PRODUCTBRAIN_EMBEDDINGS_DIR": "",
        }):
            store = Store(Path(folder) / "api.sqlite3")
            store.ingest(json.loads(Path("data/reference.json").read_text()))
            with create_server(store) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                base = f"http://127.0.0.1:{server.server_port}"

                def post(path, payload):
                    request = Request(base + path, json.dumps(payload).encode(),
                                      {"Content-Type": "application/json"})
                    with urlopen(request, timeout=5) as response:
                        return json.load(response)

                try:
                    question = {"question": "What was the social login decision?", "as_of": "2026-03-31"}
                    prior = post("/api/v1/context", question)
                    current = post("/api/v4/context", question)
                    self.assertEqual(prior["evidence"], current["evidence"])
                    self.assertTrue(current["graph_paths"])
                    for path in current["graph_paths"]:
                        self.assertLessEqual(len(path), 2)
                        for edge in path:
                            citation = edge["evidence"]
                            self.assertTrue(store.source(citation["source_version_id"]))
                    for path, body, code, status in (
                        ("/api/v4/context", {"question": 12}, "invalid_request", 400),
                        ("/api/v4/context", {**question, "mode": "semantic"}, "semantic_unavailable", 503),
                        ("/api/v4/proposals/validate", {"proposal": {}}, "invalid_proposal", 422),
                    ):
                        with self.assertRaises(HTTPError) as raised:
                            post(path, body)
                        with raised.exception as response:
                            self.assertEqual(response.status, status)
                            self.assertEqual(json.load(response)["error"]["code"], code)
                    fallback = post("/api/v4/answer", {**question, "mode": "answer", "consent": True})
                    self.assertEqual(fallback["answer_mode"], "evidence")
                    self.assertFalse(fallback["model_metadata"]["external_network"])
                    with urlopen(base + "/api/v4/models", timeout=5) as response:
                        status = json.load(response)
                    self.assertFalse(status["answer"]["configured"])
                    self.assertFalse(status["semantic"]["configured"])
                finally:
                    server.shutdown()
                    worker.join()
