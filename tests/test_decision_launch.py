"""The new default leaves existing local clients and the database alone."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen
import unittest

from productbrain.web import DeferredCompatibilityStore, create_server


class DecisionLaunchTests(unittest.TestCase):
    def test_standalone_is_scoped_and_legacy_paths_remain(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "not-yet-opened.sqlite3"
            store = DeferredCompatibilityStore(db)
            with create_server(store, 0, modern=False, decision_lab=True) as server:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                base = "http://127.0.0.1:" + str(server.server_port)
                try:
                    with urlopen(base + "/", timeout=5) as r:
                        page = r.read()
                        self.assertIn(b"Decision Lab", page)
                        self.assertNotIn(b"Workbench components", page)
                        self.assertNotIn("Set-Cookie", r.headers)
                        policy = r.headers["Content-Security-Policy"]
                        self.assertIn("connect-src 'none'", policy)
                        self.assertIn("script-src 'sha256-", policy)
                        self.assertIn("style-src 'sha256-", policy)
                        self.assertNotIn("'unsafe-inline'", policy)
                    with urlopen(base + "/landing.html", timeout=5) as r:
                        self.assertIn(b"Open the prototype", r.read())
                    with urlopen(base + "/fonts/geist-latin.woff2", timeout=5) as r:
                        self.assertEqual(r.headers.get_content_type(), "font/woff2")
                    for path in ("/chat", "/sources/absent-fixture", "/legacy", "/?session=abc"):
                        with urlopen(base + path, timeout=5) as r:
                            self.assertNotEqual(r.read(), page)
                            self.assertNotIn("connect-src 'none'", r.headers["Content-Security-Policy"])
                    self.assertFalse(db.exists())
                    with urlopen(base + "/api/v1/history", timeout=5) as r:
                        self.assertEqual(r.read(), b'{"records": []}')
                    self.assertTrue(db.is_file())
                finally:
                    server.shutdown()
                    worker.join()
