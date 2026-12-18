"""Smoke-check an installed ProductBrain wheel from outside its checkout."""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

from productbrain.evaluation import DATA
from productbrain.proposals import validate
from productbrain.store import Store
from productbrain.web import DECISION_LAB, DECISION_FILES, create_server


def main():
    for name, _ in DECISION_FILES.values():
        assert (DECISION_LAB / name).is_file(), f"Missing packaged Decision Lab file: {name}"
    for license_name in ("geist-OFL.txt", "newsreader-OFL.txt"):
        assert (DECISION_LAB / "fonts" / license_name).is_file(), license_name
    with TemporaryDirectory() as directory:
        store = Store(Path(directory) / "demo.sqlite3")
        store.ingest(json.loads((DATA / "reference.json").read_text()))
        proposal = json.loads((DATA / "v5-skill-demo-proposal.json").read_text())
        assert validate(proposal)["status"] == "ok"
        with create_server(store) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                for path in ("/chat", "/graph", "/timeline", "/sources", "/jobs", "/evaluation", "/settings"):
                    with urlopen(base + path, timeout=5) as response:
                        assets = re.findall(rb'(?:src|href)="(/ui/assets/[^"]+)"', response.read())
                    assert assets, f"No React bundle at {path}"
                    for asset in assets:
                        with urlopen(base + asset.decode(), timeout=5) as response:
                            assert response.read(), asset
                with urlopen(base + "/ui/assets/third-party-licenses.md", timeout=5) as response:
                    assert "MIT" in response.read().decode()
                request = Request(base + "/api/v4/context", json.dumps({
                    "question": "Why was social login deprioritized?"
                }).encode(), {"Content-Type": "application/json"})
                with urlopen(request, timeout=5) as response:
                    result = json.load(response)
                assert result["evidence"]
                citation = result["evidence"][0]
                with urlopen(base + "/api/v1/sources/" + citation["source_version_id"], timeout=5) as response:
                    assert json.load(response)["text"] == citation["quote"]
                print("Installed React assets, bundled notices, agent fixture and exact citation API passed")
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
