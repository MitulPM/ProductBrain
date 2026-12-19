from contextlib import closing
import sqlite3
import unittest

from engine.python.name_lookup import NameLookup, normalize


class NameLookupTests(unittest.TestCase):
    def test_shared_labels_stay_scoped_and_cursor_cannot_cross_scope(self):
        with closing(sqlite3.connect(":memory:")) as db:
            lookup = NameLookup(db)
            db.executemany("INSERT INTO indexed_names VALUES (?,?,?,?,?,?)", [
                ("p1","legacy","starter","01","Starter",1),
                ("p1","legacy","starter","02","Studio",0),
                ("p1","legacy","starter","03","Starter",1),
                ("p1","active","starter","04","Unrelated cohort",1),
                ("p2","legacy","starter","05","Unrelated product",1),
            ])
            first = lookup.lookup("p1","legacy","  STARTER ", expanded=True, limit=1)
            self.assertEqual(first["candidates"][0]["identity"], "01")
            second = lookup.lookup("p1","legacy","starter", expanded=True, after=first["next"])
            self.assertEqual([item["identity"] for item in second["candidates"]], ["02","03"])
            self.assertIsNone(second["next"])
            for product, cohort, expanded in (("p2","legacy",True),("p1","active",True),("p1","legacy",False)):
                with self.assertRaises(ValueError):
                    lookup.lookup(product,cohort,"starter", expanded=expanded, after=first["next"])
            self.assertEqual([item["identity"] for item in lookup.lookup("p1","legacy","starter")["candidates"]],["01","03"])

    def test_unicode_equivalence_does_not_rewrite_display_name(self):
        self.assertEqual(normalize(" Équipe   Alpha "), normalize("E\u0301QUIPE alpha"))
        with self.assertRaises(ValueError):
            normalize("Name\u0000")

    def test_exact_key_is_scoped_case_sensitive_and_does_not_choose_a_revision(self):
        with closing(sqlite3.connect(":memory:")) as db:
            lookup = NameLookup(db)
            db.executemany("INSERT INTO indexed_identity_revisions VALUES (?,?,?,?,?)", [
                ("p1","legacy","Plan-A","alpha","Starter"),
                ("p1","legacy","Plan-A","beta","Studio"),
                ("p1","active","Plan-A","gamma","Other cohort"),
                ("p2","legacy","Plan-A","delta","Other product"),
            ])
            first = lookup.exact("p1","legacy","Plan-A", limit=1)
            self.assertEqual(first, {"candidates":[
                {"identity":"Plan-A","revision":"alpha","label":"Starter"},
            ], "truncated":True})
            pinned = lookup.exact("p1","legacy","Plan-A", revision="beta")
            self.assertEqual(pinned, {"candidates":[
                {"identity":"Plan-A","revision":"beta","label":"Studio"},
            ], "truncated":False})
            for product, cohort, identity, revision in [
                ("p1","legacy","plan-a","alpha"), ("p1","legacy","Plan-A","gamma"),
                ("p2","legacy","Plan-A","beta"),
            ]:
                self.assertEqual(lookup.exact(product,cohort,identity,revision=revision),
                                 {"candidates":[], "truncated":False})

    def test_projection_initialization_does_not_commit_caller_transaction(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE unrelated (value TEXT NOT NULL)")
            db.execute("INSERT INTO unrelated VALUES ('uncommitted')")
            NameLookup(db)
            db.rollback()
            self.assertEqual(db.execute("SELECT count(*) FROM unrelated").fetchone(), (0,))
