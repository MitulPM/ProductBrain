from contextlib import closing
import sqlite3
import unittest

from engine.python.evidence_provenance import PassageKey, Provenance


class ProvenanceTests(unittest.TestCase):
    def test_copies_and_correction_share_an_origin_and_unknown_stays_visible(self):
        original, echo1, echo2, corrected, unknown = [PassageKey(k,1,1)
                    for k in ("complaint#text","sales-a#text","sales-b#text","correction#text","note#text")]
        known = {("relay",item) for item in (original,echo1,echo2,corrected,unknown)}
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            p = Provenance(db,lambda product,item:(product,item) in known)
            db.execute("BEGIN IMMEDIATE")
            with db:
                p.add("relay",original,origin="call-1")
                p.add("relay",echo1,relation="derivation",parent=original)
                p.add("relay",echo2,relation="derivation",parent=echo1)
                p.add("relay",corrected,relation="correction",parent=original)
                p.add("relay",unknown)
                for passage in (original,echo1,echo2,corrected,unknown):
                    p.link("relay",passage,"billing-claim-v1")
                with self.assertRaises(ValueError):
                    p.add("other",echo1,relation="derivation",parent=original)
            summary = p.summary("relay","billing-claim-v1")
            self.assertEqual((summary["known_origins"],summary["unknown_independence"]),(1,1))
            self.assertEqual(len(summary["quotes"]),5)
            self.assertEqual(p.read("relay",corrected)["parent"],original)
            self.assertEqual(p.affected("relay",corrected)["assertions"],["billing-claim-v1"])
            self.assertEqual(p.affected("other",corrected)["assertions"],[])
            self.assertEqual(p.summary("relay","billing-claim-v1",enabled=False)["quotes"],summary["quotes"])
            self.assertIsNone(p.summary("relay","billing-claim-v1",limit=2)["known_origins"])
            known.remove(("relay",original))
            partial = p.summary("relay","billing-claim-v1")
            self.assertTrue(partial["partial"])
            self.assertIsNone(partial["known_origins"])
            correction = next(r for r in partial["quotes"] if r["passage"]==corrected)
            self.assertIsNone(correction["parent"])
            self.assertIsNone(correction["origin"])
            indirect = next(r for r in partial["quotes"] if r["passage"]==echo2)
            self.assertEqual(indirect["parent"],echo1)
            self.assertIsNone(indirect["origin"])
