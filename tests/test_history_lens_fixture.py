from pathlib import Path
import tempfile
import unittest

from engine.python.history_fixture import action
from engine.python.history_lens_fixture import EARLY, NOW, MEMO


class HistoryLensFixtureTest(unittest.TestCase):
    def test_marked_adapter_scope_exact_source_and_no_denied_suppression(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            snapshot = {"operation":"snapshot","scope":"pilot","enabled":True,"effective":NOW,"recorded":NOW}
            self.assertEqual(action(root,snapshot), {"state":"unavailable"})
            self.assertEqual(list(root.iterdir()), [])
            view = action(root,snapshot,enabled=True)
            self.assertEqual({row["revision"] for row in view["applicable"]}, {"r2","r4"})
            self.assertEqual([row["revision"] for row in view["unknown"]], ["r3"])
            self.assertEqual(view["scope"]["cohort"], "pilot")
            earlier = action(root,{**snapshot,"effective":EARLY,"recorded":EARLY},enabled=True)
            self.assertEqual([row["revision"] for row in earlier["events"]], ["r1"])
            exact = {"operation":"exact","scope":"pilot","enabled":True,"revision":"r2"}
            selected = action(root,exact,enabled=True)
            self.assertEqual(selected["row"]["receipt"]["recipient"], "Named fixture reviewer")
            citation = selected["row"]["citation"]
            source_query = {**exact,"operation":"source","citation":citation}
            self.assertEqual(action(root,source_query,enabled=True)["text"].encode(), MEMO)
            self.assertEqual(action(root,{**source_query,"citation":"forged#text"},enabled=True), {"state":"unavailable"})
            self.assertEqual(action(root,{**source_query,"scope":"restricted-pilot"},enabled=True), {"state":"unavailable"})
            restricted = action(root,{**snapshot,"scope":"restricted-pilot"},enabled=True)
            self.assertEqual([row["revision"] for row in restricted["applicable"]], ["r1"])
            self.assertEqual(action(root,{**snapshot,"enabled":False},enabled=True)["state"], "time_lens_disabled")
            self.assertEqual(action(root,{**source_query,"enabled":False},enabled=True)["text"].encode(), MEMO)
            later = action(root,{"operation":"later","scope":"pilot","enabled":True,"recorded":EARLY},enabled=True)
            self.assertEqual([row["revision"] for row in later["rows"]], ["r2"])
