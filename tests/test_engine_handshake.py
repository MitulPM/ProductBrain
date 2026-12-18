import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from engine.python.handshake import ENGINE_VERSION, respond

ENTRY = Path(__file__).resolve().parents[1] / "engine/python/handshake.py"
CHALLENGE = "49273d36e44095387014270f144b3fb9"


class EngineHandshakeTest(unittest.TestCase):
    def test_runs_from_directory_with_spaces_without_creating_state(self):
        with TemporaryDirectory(prefix="ProductBrain first launch ") as cwd:
            result = subprocess.run(
                [sys.executable, str(ENTRY), "--handshake", CHALLENGE],
                cwd=cwd, capture_output=True, text=True, timeout=10, check=True,
            )
            packet = json.loads(result.stdout)
            self.assertEqual(packet["engine"], "productbrain")
            self.assertEqual(packet["engine_version"], ENGINE_VERSION)
            self.assertEqual(packet["protocol_version"], 1)
            self.assertEqual(packet["challenge"], CHALLENGE)
            self.assertIn(packet["target_arch"], {"x86_64", "aarch64"})
            self.assertEqual(result.stderr, "")
            self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_rejects_non_handshake_arguments_and_invalid_challenge(self):
        for args in ([], ["--open", "database.sqlite3"], ["--handshake", "not-hex"]):
            result = subprocess.run(
                [sys.executable, str(ENTRY), *args], capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_fails_closed_on_unrecognized_architecture(self):
        with patch("platform.machine", return_value="unknown"):
            with self.assertRaisesRegex(ValueError, "host is not recognized"):
                respond(["--handshake", CHALLENGE])
