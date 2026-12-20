from contextlib import closing
import sqlite3
import unittest

from engine.python.scoped_retrieval import Retrieval, Scope


class RetrievalTests(unittest.TestCase):
    def test_wrong_scopes_neither_displace_hit_nor_affect_rank_and_exact_survives(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            work = Scope("relay","pilot","comment")
            outside = [Scope("other","pilot","comment"),Scope("relay","general","comment"),
                       Scope("relay","pilot","bill")]
            service = Retrieval(db)
            db.execute("BEGIN IMMEDIATE")
            with db:
                service.add(work,"no-seat","r2","p-exact","guest guest comment no paid seats")
                service.add(work,"existing","r9","p-legacy","existing guest comment")
            first = service.find(work,"guest comment",limit=1)
            self.assertEqual(first["hits"],[{"key":"no-seat","revision":"r2","passage":"p-exact","rank":3}])
            db.execute("BEGIN IMMEDIATE")
            with db:
                for scope in outside:
                    for i in range(96):
                        service.add(scope,str(i),"foreign","foreign#text","guest comment " * 15)
                service.add(work,"late","r4","p-new","guest " * 12)
            second = service.find(work,"guest comment",limit=1,after=first["next"])
            self.assertEqual([r["key"] for r in second["hits"]],["existing"])
            self.assertIsNone(second["next"])
            self.assertEqual(service.find(work,"guest comment")["hits"][1],first["hits"][0])
            for scope in outside:
                with self.assertRaises(ValueError):
                    service.find(scope,"guest comment",after=first["next"])
                self.assertIsNone(service.exact(scope,"no-seat"))
            self.assertEqual(service.find(work,'guest" OR ) ***')["hits"][0]["key"],"late")
            disabled = Retrieval(db,index=False)
            self.assertEqual(disabled.find(work,"guest")["state"],"index_disabled")
            self.assertEqual(disabled.exact(work,"no-seat")["passage"],"p-exact")

    def test_installed_fixture_inputs_and_metrics_at_local_boundary(self):
        from tempfile import TemporaryDirectory
        from engine.python.retrieval_fixture import action
        with TemporaryDirectory() as root:
            result = action(root)
            self.assertEqual(result["state"],"retrieval_fixture")
            self.assertTrue(all(result[k] for k in ("scope","exact","paging","interrupted")))
            self.assertGreater(result["bytes"],0)
            self.assertEqual([r["queries"] for r in result["metrics"]],[12,36])
            self.assertEqual([r["recall_at_3"] for r in result["metrics"]],[1,1])
