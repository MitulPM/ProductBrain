from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine.python.name_fixture import FILENAME, action


class NameFixtureTests(unittest.TestCase):
    def test_fixture_is_disabled_by_default_and_cursors_and_receipts_stay_scoped(self):
        with TemporaryDirectory() as sandbox:
            search = {"kind":"search", "product":"fixture-a", "cohort":"pilot",
                      "term":"Starter", "expanded":True, "after":None}
            self.assertEqual(action(sandbox, search), {"state":"unavailable"})
            self.assertFalse((Path(sandbox) / FILENAME).exists())
            first = action(sandbox, search, enabled=True)
            self.assertEqual(len(first["candidates"]), 5)
            second = action(sandbox, {**search, "after":first["next"]}, enabled=True)
            self.assertEqual(second["candidates"][1], {"identity":"plan-00006","label":"Studio","alias":True})
            for change in ({"product":"fixture-b"}, {"cohort":"general"}, {"expanded":False}, {"term":"Studio"}):
                self.assertEqual(action(sandbox, {**search,"after":first["next"],**change}, enabled=True),
                                 {"state":"unavailable"})
            self.assertEqual(action(sandbox, {**search,"cohort":"general"}, enabled=True)["candidates"],
                             [{"identity":"general-only","label":"General Starter","alias":True}])
            proof = {"kind":"exercise", "product":"fixture-a", "cohort":"pilot"}
            result = action(sandbox, proof, enabled=True)
            self.assertEqual(result["state"], "links")
            self.assertTrue(all(result[k] is True for k in ("preserved","recovery","scoped","incomparable")))
            self.assertEqual(action(sandbox, proof, enabled=True), result)
            self.assertEqual(action(sandbox, {**proof,"product":"fixture-b"}, enabled=True),
                             {"state":"unavailable"})
