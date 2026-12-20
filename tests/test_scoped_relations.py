from contextlib import closing
import sqlite3
import unittest

from engine.python.scoped_relations import Endpoint, PREDICATES, Relations


class RelationsTests(unittest.TestCase):
    def test_scope_snapshot_exact_reverse_and_cycles(self):
        with closing(sqlite3.connect(":memory:")) as db:
            links = Relations(db)
            root,billing,private = [Endpoint(k,"v1") for k in ("guest","billing","secret")]
            links.node("relay",root,"all","april")
            links.node("relay",billing,"pilot","april")
            links.node("relay",private,"internal","april")
            links.node("other",billing,"pilot","april")
            links.link("relay","billing-dependency",root,billing,"DEPENDS_ON","decision#1")
            links.link("relay","back",billing,root,"DEPENDS_ON","decision#2")
            links.link("relay","challenge",root,billing,"CONTRADICTS","conflict#1")
            links.link("relay","private",root,private,"DEPENDS_ON","internal#1")
            for n in range(80):
                target = Endpoint(f"hub-{n}","v1")
                links.node("relay",target,"pilot","april")
                links.link("relay",f"hub-edge-{n}",root,target,"AFFECTS",f"report#{n}")
            first = links.page("relay","pilot",root,limit=2)
            self.assertEqual([e["edge"] for e in first["edges"]],["billing-dependency","challenge"])
            late = Endpoint("late","v1")
            links.node("relay",late,"pilot","april")
            links.link("relay","late-edge",root,late,"AFFECTS","later#1")
            page = first
            seen = []
            while page["next"] is not None:
                page = links.page("relay","pilot",root,after=page["next"], limit=5)
                seen.extend(e["edge"] for e in page["edges"])
            self.assertEqual(seen,[f"hub-edge-{n}" for n in range(80)])
            with self.assertRaises(ValueError):
                links.page("relay","internal",root,after=first["next"])
            reverse = links.page("relay","pilot",billing,direction="in")
            self.assertEqual(reverse["edges"][0]["reverse_label"],"Prerequisite for")
            self.assertEqual(reverse["edges"][1]["overlap"],"incomparable")
            result = links.trace("relay","pilot",root,width=4)
            self.assertTrue(result["truncated"] and result["revisited"])
            self.assertEqual(result["paths"],[{"node":billing,"receipt":(("billing-dependency","decision#1"),)}])
            self.assertIsNone(links.exact("relay","pilot","private"))
            self.assertIsNone(links.exact("other","pilot","billing-dependency"))
            self.assertEqual(links.page("relay","pilot",root,enabled=False)["state"],"expansion_off")
            self.assertEqual(links.exact("relay","pilot","billing-dependency")["target"],billing)
            self.assertEqual(len(PREDICATES),14)

    def test_boundary_has_both_index_directions_and_reopens_exact_receipt(self):
        from tempfile import TemporaryDirectory
        from engine.python.relations_fixture import action
        with TemporaryDirectory() as sandbox:
            self.assertEqual(action(sandbox,"trace"),{"state":"unavailable"})
            result = action(sandbox,"trace",enabled=True)
            self.assertEqual(result["indexes"],[True,True])
            self.assertEqual(result["receipt"],(("seat-impact","trial#bill"),))
            self.assertEqual(result["conflict"],"symmetric_conflict")
            self.assertEqual(result["overlap"],"incomparable")
            self.assertTrue(result["scoped"] and result["exact_after_disable"])
            self.assertEqual(result,action(sandbox,"reopen",enabled=True))
