from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from engine.python.name_associations import Endpoint, NameAssociations, OwnerReview, fingerprint
from engine.python.name_lookup import NameLookup


class NameAssociationTests(unittest.TestCase):
    def test_withdrawal_keeps_original_ids_endpoints_and_receipts_after_reopen(self):
        left = Endpoint("pilot", "original", "v1")
        right = Endpoint("pilot", "renamed", "v4")
        approval = OwnerReview("p1", "review-1", fingerprint("p1", left, right))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "names.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                NameLookup(db)
                links = NameAssociations(db)
                with db:
                    db.executemany("INSERT INTO indexed_identity_revisions VALUES (?,?,?,?,?)", [
                        ("p1", "pilot", "original", "v1", "Starter"),
                        ("p1", "pilot", "renamed", "v4", "Starter"),
                        ("p2", "pilot", "foreign", "v1", "Starter"),
                    ])
                    receipt = links.append("p1", left, right, review=approval)
                    self.assertEqual(links.append("p1", left, right, review=approval), receipt)
                    self.assertEqual(links.related("p1", left)["candidates"], [])
                    self.assertEqual(links.related("p1", left, expanded=True)["candidates"],
                                     [{"receipt":receipt, "endpoint":right}])
                    self.assertEqual(links.related("p2", left, expanded=True)["candidates"], [])
                    with self.assertRaises(ValueError):
                        links.append("p1", left, right, review=approval, withdraw=receipt)
                self.assertIsNone(links.inspect("p2", receipt))
            with closing(sqlite3.connect(path)) as db:
                names = NameLookup(db)
                links = NameAssociations(db)
                db.execute("BEGIN IMMEDIATE")
                with db:
                    proof = OwnerReview("p1", "review-2",
                                        fingerprint("p1", left, right, withdraw=receipt))
                    withdrawn = links.append("p1", left, right, review=proof, withdraw=receipt)
                self.assertEqual(links.inspect("p1", receipt), {
                    "left":left, "right":right, "review":"review-1", "fingerprint":approval.fingerprint,
                    "withdraws":None, "withdrawn_by":withdrawn,
                })
                self.assertEqual(links.inspect("p1", withdrawn)["withdraws"], receipt)
                self.assertEqual(links.related("p1", left, expanded=True)["candidates"], [])
                self.assertEqual(names.exact("p1", "pilot", "original", revision="v1")["candidates"][0]["label"],
                                 "Starter")
                foreign = Endpoint("pilot", "foreign", "v1")
                db.execute("BEGIN IMMEDIATE")
                with db, self.assertRaises(ValueError):
                    links.append("p1", left, foreign, review=OwnerReview(
                        "p1", "review-3", fingerprint("p1", left, foreign)))
                self.assertEqual(db.execute("SELECT count(*) FROM name_association_receipts").fetchone(), (2,))


if __name__ == "__main__":
    unittest.main()
