"""Synthetic exact source edits and reverse dependencies, no case or packet writes."""
from dataclasses import replace
from hashlib import sha256
import sqlite3
import unittest

from engine.python.changed_evidence import ChangedEvidence, Citation, Dependencies, Dependency, Scope, SourceRevision
from engine.python.evidence_store import EvidenceStore, MissingRevision

_PRODUCT = "f"*32
_SCOPE = Scope("fixture-workspace",_PRODUCT,"fixture-owner","fixture-epoch")
_PACKET = sha256(b"existing exact packet bytes").hexdigest()
_RECEIPT = sha256(b"existing receipt bytes").hexdigest()
_OLD = b"# Guest policy\r\nEarlier invites keep access.\r\nPaid editors can edit.\r\nNew guests cannot add a seat.\r\n"
_NEW = b"# Guest policy\r\nEarlier invites need review.\r\nPaid editors can edit.\nNew guests cannot add a seat.\r\n"


class ChangedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(self.db.close)
        self.evidence=EvidenceStore(self.db)
        self.owner=object()
        self.revoked=set()
        self.complete=True
        self.edges=[]
        self.time={}
        with self.db:
            self.db.execute("CREATE TABLE fixture_policy (version TEXT,packet BLOB,receipt BLOB)")
            self.db.execute("INSERT INTO fixture_policy VALUES ('v1',?,?)",(b"packet bytes",b"receipt bytes"))
        self.router=self.open()

    def open(self, *, enabled=True):
        def resolve(db,actor,scope,reference):
            self.assertIs(db,self.db)
            self.assertTrue(db.in_transaction)
            if actor is not self.owner or scope!=_SCOPE or reference in self.revoked:
                return None
            try:
                found=self.evidence.passage(scope.product,reference)
                prior=self.evidence.prior_of(scope.product,reference)
            except MissingRevision:
                return None
            return SourceRevision(scope,found["source_id"],reference,prior,self.time[reference],
                                  found["content_sha"],found["raw"])

        def dependencies(db,actor,scope,old_ref):
            self.assertIs(db,self.db)
            self.assertTrue(db.in_transaction)
            self.assertIs(actor,self.owner)
            return Dependencies(scope,old_ref,self.complete,tuple(self.edges))

        return ChangedEvidence(self.db,resolve,dependencies,enabled=enabled)

    def add(self, raw, previous=None):
        ref=self.evidence.ingest(_PRODUCT,"Policy.md",raw,previous)
        self.time[ref]=100+len(self.time)
        return ref

    def edge(self, old, first,last, case, cohort):
        link=Dependency(_SCOPE,Citation(old,first,last),case,cohort,"decision-v1",_PACKET,_RECEIPT)
        self.edges.append(link)
        return link

    def test_one_exception_and_line_ending_format_produce_one_material_question(self):
        old=self.add(_OLD)
        new=self.add(_NEW,old)
        edge=self.edge(old,2,2,"older-invites","early-guests")
        self.edges.append(edge)
        self.edge(old,3,3,"paid-editors","paid")
        self.edge(old,4,4,"guest-billing","new-guests")
        prior=self.db.execute("SELECT * FROM fixture_policy").fetchone()
        result=self.router.preview(self.owner,_SCOPE,old,new)
        self.assertEqual(result["state"],"routed")
        self.assertFalse(result["intent_changed"])
        self.assertEqual([question["case"] for question in result["proposals"]],["older-invites"])
        proposal=result["proposals"][0]
        self.assertEqual((proposal["prior_decision_revision"],proposal["prior_packet"],proposal["prior_receipt"]),
                         ("decision-v1",_PACKET,_RECEIPT))
        self.assertEqual((proposal["options"],proposal["default"],proposal["authority"]),
                         (["keep","revise","defer"],None,"preview_only"))
        self.assertEqual(len(proposal["passages"]),1)
        span=proposal["passages"][0]
        self.assertEqual((span["before"]["text"],span["after"]["text"]),
                         ("Earlier invites keep access.\r\n","Earlier invites need review.\r\n"))
        self.assertEqual(span["reason"],"The source wording cited by this case was edited.")
        self.assertEqual([(item["case"],item["status"]) for item in result["locator_notes"]],
                         [("paid-editors","formatting_only")])
        self.assertNotIn("guest-billing",str(result))
        self.assertEqual(self.router.preview(self.owner,_SCOPE,old,new),result)
        self.assertEqual(self.db.execute("SELECT * FROM fixture_policy").fetchone(),prior)
        self.assertEqual(self.evidence.passage(_PRODUCT,old)["raw"],_OLD)

    def test_aligned_relocation_changes_locator_without_changing_intent(self):
        one=self.add(_OLD)
        two=self.add(b"Introductory note.\r\n"+_OLD,one)
        self.edge(one,2,2,"older-invites","early-guests")
        result=self.router.preview(self.owner,_SCOPE,one,two)
        self.assertEqual(result["proposals"],[])
        note=result["locator_notes"][0]
        self.assertEqual((note["status"],note["before"]["first"],note["after"]["first"]),("relocated",2,3))
        self.assertEqual(note["before"]["digest"],note["after"]["digest"])
        self.assertFalse(note["automatically_remapped"])
        self.assertFalse(result["intent_changed"])

    def test_adjacent_unrelated_edits_do_not_open_cases_and_broad_edits_do_not_guess(self):
        one=self.add(_OLD)
        two=self.add(_NEW,one)
        self.edge(one,4,4,"guest-billing","new-guests")
        self.assertEqual(self.router.preview(self.owner,_SCOPE,one,two)["proposals"],[])
        three=self.add(b"# Guest policy\r\nUnknown access rule.\r\nUnknown paid role.\r\nNew guests cannot add a seat.\r\n",one)
        self.edge(one,2,2,"older-invites","early-guests")
        unclear=self.router.preview(self.owner,_SCOPE,one,three)["proposals"]
        self.assertEqual([row["case"] for row in unclear],["older-invites"])
        self.assertEqual(unclear[0]["passages"][0]["status"],"mapping_unresolved")
        self.assertIsNone(unclear[0]["passages"][0]["after"])

    def test_denied_revoked_wrong_lineage_and_crossed_scope_do_not_expose_existence(self):
        old=self.add(_OLD)
        next_=self.add(_NEW,old)
        other=self.add(b"Elsewhere.\n")
        self.edge(old,2,2,"older-invites","early-guests")
        self.assertEqual(self.router.preview(object(),_SCOPE,old,next_),{"state":"unavailable"})
        self.assertEqual(self.router.preview(self.owner,replace(_SCOPE,audience="agent"),old,next_),{"state":"unavailable"})
        self.assertEqual(self.router.preview(self.owner,_SCOPE,old,other),{"state":"unavailable"})
        self.assertEqual(self.router.preview(self.owner,_SCOPE,next_,old),{"state":"unavailable"})
        for revoked in (old,next_):
            self.revoked.add(revoked)
            self.assertEqual(self.router.preview(self.owner,_SCOPE,old,next_),{"state":"unavailable"})
            self.assertEqual(self.open(enabled=False).preview(self.owner,_SCOPE,old,next_),{"state":"unavailable"})
            self.revoked.clear()

    def test_missing_authorized_coverage_or_conflicting_case_lineage_only_returns_dates(self):
        old=self.add(_OLD)
        new=self.add(_NEW,old)
        edge=self.edge(old,2,2,"older-invites","early-guests")
        self.edges.append(replace(edge,previous_packet="0"*64))
        result=self.router.preview(self.owner,_SCOPE,old,new)
        self.assertEqual((result["state"],result["reason"]),("revision_list","dependency_lineage_ambiguous"))
        self.assertNotIn("invites",str(result))
        self.edges.pop()
        self.complete=False
        fallback=self.router.preview(self.owner,_SCOPE,old,new)
        self.assertEqual((fallback["state"],fallback["reason"]),("revision_list","dependency_coverage_incomplete"))
        disabled=self.open(enabled=False).preview(self.owner,_SCOPE,old,new)
        self.assertEqual(disabled["reason"],"prioritization_disabled")
        self.assertEqual(disabled["revisions"],fallback["revisions"])

    def test_over_budget_changed_quote_is_unresolved_not_claimed_removed(self):
        old=self.add(b"Scope.\nKnown wording.\nEnd.\n")
        new=self.add(b"Scope.\n"+ b"w"*9000 + b"\nEnd.\n",old)
        self.edge(old,2,2,"older-invites","early-guests")
        result=self.router.preview(self.owner,_SCOPE,old,new)
        hint=result["proposals"][0]["passages"][0]
        self.assertEqual(hint["status"],"mapping_unresolved")
        self.assertIsNone(hint["after"])
        self.assertNotIn("removed",hint["reason"])

    def test_large_revision_uses_only_dated_list(self):
        old=self.add(b"a"*70000)
        new=self.add(b"b"*70000,old)
        result=self.router.preview(self.owner,_SCOPE,old,new)
        self.assertEqual((result["state"],result["reason"]),("revision_list","revision_too_large_for_passage_routing"))
        self.assertEqual(len(result["revisions"]),2)
        self.assertNotIn("text",result["revisions"][0])


if __name__ == "__main__":
    unittest.main()
