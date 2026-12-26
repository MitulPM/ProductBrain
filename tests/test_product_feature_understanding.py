from base64 import b64encode
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from engine.python.overview_api import action as overview
from engine.python.feature_owner import FeatureOwner
from engine.python.evidence_api import action as evidence


class ProductFeatureUnderstanding(TestCase):
    def setUp(self):
        from test_feature_owner import FeatureMembershipTest
        self.fixture=FeatureMembershipTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root
        self.owner=self.fixture.owner
        self.query={"scope":"current-feature-understanding","request":"f"*32}

    def test_exact_current_feature_then_corrected_record_without_approval_mutation(self):
        f=self.fixture
        self.assertEqual(overview(self.root,self.query,approval_owner=self.owner)["rows"],[])
        record=f.confirm(f.preview())
        self.assertEqual(record["state"],"recorded")
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        summary=overview(str(self.root),self.query,approval_owner=self.owner)
        self.assertEqual(summary["state"],"feature_understanding")
        self.assertEqual(summary["product"],f.product)
        self.assertEqual(summary["rows"],[{"feature":record["feature"],"receipt":record["receipt"],
            "recorded_title":"Guest commenting","state":"current","reviewed_cases":2,
            "case_scopes":["General case · role: guest","Scoped exception · plan: enterprise · role: guest"],
            "open_question":"conflicting_reports","promise":"unknown","measured_outcome":"not_checked"}])
        self.assertEqual({p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")},before)
        self.assertEqual(overview(self.root,self.query),{"state":"unavailable"})
        self.assertEqual(evidence(self.root,"add_evidence",{"caption":"Report.md","bytes":b64encode(b"Corrected report.\r\n").decode(),
                         "replaces":f.refs[3]})["state"],"added")
        stale=overview(self.root,self.query,approval_owner=self.owner)
        self.assertEqual(stale["rows"],[{"feature":record["feature"],"receipt":record["receipt"],"recorded_title":"Guest commenting","state":"needs_review"}])
        self.assertEqual((self.root/"local-features-v1.sqlite3").read_bytes(),before["local-features-v1.sqlite3"])
        self.assertEqual((self.root/"local-approvals-v1.sqlite3").read_bytes(),before["local-approvals-v1.sqlite3"])

    def test_no_report_membership_summary_does_not_infer_observations(self):
        f=self.fixture
        f.request={**f.request,"reports":[]}
        record=f.confirm(f.preview())
        before={p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        result=overview(self.root,self.query,approval_owner=self.owner)
        row=result["rows"][0]
        self.assertEqual((row["receipt"],row["state"],row["open_question"],row["measured_outcome"]),
                         (record["receipt"],"current","no_reports","not_checked"))
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.glob("*.sqlite3")})

    def test_mid_read_correction_refuses_summary(self):
        f=self.fixture
        record=f.confirm(f.preview())
        original=FeatureOwner.__call__
        reads=0
        def racing(instance,op,payload):
            nonlocal reads
            if op=="read_feature":
                reads+=1
                if reads==2:evidence(self.root,"add_evidence",{"caption":"Report.md","bytes":b64encode(b"Mid-read correction.\n").decode(),"replaces":f.refs[3]})
            return original(instance,op,payload)
        with patch.object(FeatureOwner,"__call__",racing):
            self.assertEqual(overview(self.root,self.query,approval_owner=self.owner),{"state":"unavailable"})
        self.assertEqual(reads,2)
        stale=overview(self.root,self.query,approval_owner=self.owner)
        self.assertEqual(stale["rows"][0]["receipt"],record["receipt"])
        self.assertEqual(stale["rows"][0]["state"],"needs_review")

    def test_descriptor_scoped_summary_never_follows_replaced_path(self):
        import shutil
        from engine.python.workspace_lock import own_workspace
        from engine.python.approval_owner import ApprovalOwner
        from engine.python.draft_api import action as draft
        f=self.fixture
        record=f.confirm(f.preview())
        moved=self.root.with_name(self.root.name+"-moved")
        try:
            with own_workspace(self.root) as fd:
                path=f"/proc/self/fd/{fd}"
                authenticated=ApprovalOwner(path,workspace_identity="1:1",session="5"*32,clock=lambda:f.now)
                self.root.rename(moved)
                self.root.mkdir(mode=0o700)
                replacement=draft(self.root,"read_draft",None)["record"]["product"]
                exact=overview(path,self.query,approval_owner=authenticated)
                self.assertEqual(exact["product"],f.product)
                self.assertNotEqual(exact["product"],replacement)
                self.assertEqual(exact["rows"][0]["receipt"],record["receipt"])
                self.assertEqual(overview(self.root,self.query,approval_owner=authenticated),{"state":"unavailable"})
                self.assertFalse((self.root/"local-features-v1.sqlite3").exists())
        finally:
            if moved.exists():shutil.rmtree(moved)
