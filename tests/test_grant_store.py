import sqlite3
import unittest

from engine.python.grant_store import Denied, GrantStore


class LocalGrantStoreTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.owner = object()
        self.clock = 100
        self.store = GrantStore(self.db, "current", self.owner, now=lambda: self.clock)

    def issue(self, principal="agent-a", ttl=30):
        return self.store.issue(self.owner, principal, "product-a", "r1#text", ["reference", "bytes"], ttl)

    def authorize(self, issued, principal="agent-a", product="product-a", reference="r1#text", fields=("reference",)):
        return self.store.authorize(issued["token"], principal, product, "read_evidence", reference, fields)

    def test_selected_fields_and_no_raw_secret_in_store(self):
        issued = self.issue()
        grant = self.authorize(issued)
        self.assertEqual(self.store.deliver(grant, {"reference":"r1#text", "bytes":"private", "caption":"hidden"}),
                         {"reference":"r1#text"})
        self.assertNotIn(issued["token"], "\n".join(self.db.iterdump()))
        self.assertNotIn(grant.token_hash, repr(grant))

    def test_denials_do_not_disclose_metadata_or_allow_self_grants(self):
        issued = self.issue()
        outcomes = []
        for op in (
            lambda: self.authorize(issued, product="similar-title"),
            lambda: self.authorize(issued, principal="other-agent"),
            lambda: self.authorize(issued, reference="r2#text"),
            lambda: self.authorize(issued, fields=("caption",)),
            lambda: self.store.issue(issued["token"], "agent-a", "product-a", "r1#text", ["reference"], 20),
            lambda: self.store.revoke(issued["token"], issued["id"]),
        ):
            with self.assertRaises(Denied) as error:
                op()
            outcomes.append(str(error.exception))
        self.assertEqual(set(outcomes), {"Access is not available."})

    def test_expiry_is_inclusive_and_incarnation_rotates_authority(self):
        issued = self.issue(ttl=1)
        self.authorize(issued)
        self.clock += 1
        with self.assertRaises(Denied):
            self.authorize(issued)
        altered = GrantStore(self.db, "new_incarnation", self.owner, now=lambda: 100)
        with self.assertRaises(Denied):
            altered.authorize(issued["token"], "agent-a", "product-a", "read_evidence", "r1#text", ("reference",))

    def test_revocation_blocks_prepared_read_but_not_unrelated_work(self):
        a, b = self.issue(), self.issue("agent-b")
        prepared = self.authorize(a)
        untouched = self.authorize(b, principal="agent-b")
        self.store.revoke(self.owner, a["id"])
        with self.assertRaises(Denied):
            self.store.deliver(prepared, {"reference":"r1#text"})
        with self.assertRaises(Denied):
            self.authorize(a)
        self.assertEqual(self.store.deliver(untouched, {"reference":"r1#text"}), {"reference":"r1#text"})

    def test_unknown_or_reversed_clock_fences_instance(self):
        for invalid in (float("nan"),float("inf"),True,None,99):
            with self.subTest(invalid=invalid):
                db=sqlite3.connect(":memory:",isolation_level=None)
                clock=[100]
                store=GrantStore(db,"current",self.owner,now=lambda:clock[0])
                try:
                    grant=store.issue(self.owner,"agent-a","product-a","r1#text",["reference"],30)
                    lease=store.authorize(grant["token"],"agent-a","product-a","read_evidence","r1#text",("reference",))
                    clock[0]=invalid
                    with self.assertRaises(Denied):
                        store.deliver(lease,{"reference":"r1#text"})
                    clock[0]=101
                    with self.assertRaises(Denied):
                        store.authorize(grant["token"],"agent-a","product-a","read_evidence","r1#text",("reference",))
                    with self.assertRaises(Denied):
                        store.issue(self.owner,"agent-a","product-a","r1#text",["reference"],30)
                    # Revocation remains available even when clock is failed.
                    store.revoke(self.owner,grant["id"])
                    self.assertEqual(db.execute("SELECT revoked,generation FROM local_grants").fetchone(),(1,2))
                finally:db.close()

    def test_malformed_stored_scope_never_leaks_or_authorizes(self):
        grant=self.issue()
        for corrupted in ("not-json",'{"reference":true}','["reference","reference"]','["private"]'):
            self.db.execute("UPDATE local_grants SET fields=? WHERE grant_id=?",(corrupted,grant["id"]))
            with self.assertRaises(Denied) as error:
                self.authorize(grant)
            self.assertEqual(str(error.exception),"Access is not available.")
