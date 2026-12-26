from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import json
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_artifact_document import LocalArtifactDocument
from engine.python.local_reviewed_contract import reviewed_contract


class OrdinaryReviewedContractTests(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)/"workspace";self.root.mkdir(mode=0o700)
        self.destination=Path(folder.name)/"private";self.destination.mkdir(mode=0o700)
        case="c"*32
        with closing(DraftStore(self.root/"drafts-v1.sqlite3")) as drafts:
            initial=drafts.initial()
            body=initial["body"]
            body["cases"].append({"id":case,"name":"Guest comment","condition":"Next guest invitation",
                                  "outcome":"Guest can comment without increasing paid seats."})
            body["active_case"]=case
            saved=drafts.save(initial["product"],initial["draft"],0,body)
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            # Context is intentionally not a verbatim typed check or owner
            # promise. Never fabricate portable literal-source authorization.
            self.ref=EvidenceStore(db).ingest(saved["product"],"Reviewed invitation.md",b"Customer invitation context.\r\n")
        self.citation={"reference":self.ref,"start_line":None,"end_line":None}
        clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
        self.owner=ApprovalOwner(self.root,workspace_identity="1:1",session="9"*32,clock=clock)
        fields={"product":saved["product"],"case_id":case}
        data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
              "locators":[self.citation],"metadata":{"conditions":[{"condition":"Next guest invitation"}],
              "outcome":"Guest can comment without increasing paid seats.",
              "protections":{"state":"recorded","items":["Existing paid editor access stays.","No extra paid seat.","=2+2"]},
              "exclusions":{"state":"recorded","items":["Older guest invitations."]},
              "questions":{"state":"recorded","items":["Earlier eligibility unresolved."]},
              "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
        review=self.owner("prepare_baseline",data)
        accepted=self.owner("approve_baseline",{**data,"choice":"approve_selected","attempt":"1"*32,"review_digest":review["review_digest"]})
        self.assertEqual(accepted["state"],"recorded")
        self.check_owner=CheckReviewOwner(self.owner)
        check_input={**fields,"baseline_receipt":accepted["receipt"],"expected_comment":True,"expected_seats":10}
        typed=self.check_owner("prepare_build_checks",check_input)
        checked=self.check_owner("approve_build_checks",{**check_input,"choice":"approve_checks","attempt":"4"*32,"review_digest":typed["review_digest"]})
        self.assertEqual(checked["state"],"reviewed_checks")
        self.request={**fields,"kind":"reviewed_check_contract","draft":saved["draft"],"revision":saved["revision"],
            "receipt":saved["receipt"],"baseline_receipt":accepted["receipt"],"baseline_version":accepted["version"],
            "citation":self.citation,"check_receipt":checked["check_receipt"],"format":"engineering-markdown","audience":"engineering"}
        self.documents=LocalArtifactDocument(self.owner)

    def prepare(self,fmt,audience):
        result=self.documents.prepare({**self.request,"format":fmt,"audience":audience})
        self.assertEqual(result["state"],"document_preview")
        return result

    def save(self,preview):
        info=self.destination.stat()
        result=self.documents.save_reviewed({"ticket":preview["ticket"],"digest":preview["digest"],
                   "format":preview["format"],"choice":"save_reviewed_copy"},
                   {"path":str(self.destination),"device":info.st_dev,"inode":info.st_ino})
        self.assertEqual(result["state"],"saved_private_copy")
        path=self.destination/result["filename"]
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertEqual(path.read_bytes(),preview["document"].encode("utf-8"))
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),preview["digest"])
        return path

    def test_exact_typed_and_blocked_three_local_files(self):
        before={path.name:path.read_bytes() for path in self.root.iterdir()}
        engineering=self.prepare("engineering-markdown","engineering")
        md=self.save(engineering)
        agent=self.prepare("coding-agent-json","coding-agent")
        js=self.save(agent)
        qa=self.prepare("qa-csv","qa")
        sheet=self.save(qa)
        artifact=json.loads(js.read_bytes())
        self.assertEqual(artifact["schema"],"productbrain-reviewed-check-contract-v1")
        for preview in (engineering,agent,qa):
            self.assertEqual(artifact["checksDigest"],preview["display"]["checksDigest"])
            self.assertEqual(artifact["checks"],preview["display"]["checks"])
            self.assertEqual(artifact["scope"],preview["display"]["scope"])
        ready=[row for row in artifact["checks"] if row["status"]=="ready"]
        self.assertEqual([row["id"] for row in ready],["comment","paid-seats"])
        self.assertEqual(ready[0]["expected"],{"unit":"boolean","operator":"eq","value":True})
        self.assertEqual(ready[1]["expected"],{"unit":"seats","operator":"eq","value":10})
        self.assertEqual(ready[1]["forbidden"],{"unit":"seats","operator":"ne","value":10})
        self.assertTrue(ready[1]["protected"])
        blocked=[row for row in artifact["checks"] if row["status"]=="blocked"]
        self.assertTrue(all(row["expected"] is None and row["forbidden"] is None for row in blocked))
        self.assertIn("No extra paid seat.",[row["wording"] for row in blocked])
        self.assertIn("Earlier eligibility unresolved.",[row["wording"] for row in blocked])
        self.assertIn("Older guest invitations.",[row["wording"] for row in blocked])
        self.assertFalse(artifact["transferAllowed"]);self.assertFalse(artifact["executionAllowed"])
        self.assertNotIn("handoffDigest",artifact)
        self.assertNotIn(str(self.root),js.read_text())
        self.assertIn("not verbatim proof",artifact["source"]["attribution"])
        with sheet.open(encoding="utf-8",newline="") as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),len(artifact["checks"]))
        for row in rows:
            self.assertEqual(row["checksDigest"],artifact["checksDigest"])
            self.assertEqual(json.loads(row["scope"]),artifact["scope"])
        seats=next(row for row in rows if row["id"]=="paid-seats")
        self.assertEqual(json.loads(seats["forbidden"]),ready[1]["forbidden"])
        formula=next(row for row in rows if row["wording"].endswith("=2+2"))
        self.assertEqual(formula["wording"],"'=2+2")
        self.assertIn("wording",json.loads(formula["neutralizedColumns"]))
        self.assertIn(artifact["checksDigest"],md.read_text())
        self.assertEqual({path.name:path.read_bytes() for path in self.root.iterdir()},before)

    @skipUnless(shutil.which("pandoc"),"Pandoc GFM reader unavailable")
    def test_real_markdown_reader_exact_typed_payload(self):
        preview=self.prepare("engineering-markdown","engineering")
        path=self.save(preview)
        parsed=json.loads(subprocess.run(["pandoc","-f","gfm","-t","json",str(path)],capture_output=True,check=True,timeout=10).stdout)
        blocks=[item for item in parsed["blocks"] if item["t"]=="CodeBlock"]
        self.assertEqual(len(blocks),1)
        artifact=json.loads(blocks[0]["c"][1])
        self.assertEqual(artifact["checks"],preview["display"]["checks"])
        self.assertEqual(artifact["checksDigest"],preview["display"]["checksDigest"])
        self.assertEqual(artifact["scope"],preview["display"]["scope"])

    def test_real_csv_budget_failure_is_format_only_and_scope_bound(self):
        self.owner.clock=lambda:datetime(2026,12,20,18,tzinfo=timezone.utc)
        r=self.request
        source={"product":r["product"],"case_id":r["case_id"],"draft":r["draft"],"draft_revision":r["revision"],"draft_receipt":r["receipt"],
                "locators":[r["citation"]],"metadata":{"conditions":[{"condition":"Next guest invitation"}],
                "outcome":"Guest can comment without increasing paid seats.",
                "protections":{"state":"recorded","items":[f"Protection {i+1}: "+("A restricted customer outcome must remain unchanged after this release. "*10) for i in range(8)]},
                "exclusions":{"state":"recorded","items":["Older guest invitations."]},"questions":{"state":"recorded","items":["Earlier eligibility unresolved."]},
                "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
        review=self.owner("prepare_baseline",source)
        accepted=self.owner("approve_baseline",{**source,"choice":"approve_selected","attempt":"5"*32,"review_digest":review["review_digest"]})
        self.assertEqual(accepted["state"],"recorded")
        request={"product":r["product"],"case_id":r["case_id"],"baseline_receipt":accepted["receipt"],"expected_comment":True,"expected_seats":10}
        review=self.check_owner("prepare_build_checks",request)
        typed=self.check_owner("approve_build_checks",{**request,"choice":"approve_checks","attempt":"6"*32,"review_digest":review["review_digest"]})
        self.assertEqual(typed["state"],"reviewed_checks")
        self.request={**r,"baseline_receipt":accepted["receipt"],"baseline_version":accepted["version"],"check_receipt":typed["check_receipt"]}
        before={path.name:path.read_bytes() for path in self.root.iterdir()}
        prior=self.prepare("engineering-markdown","engineering")
        csv_request={**self.request,"format":"qa-csv","audience":"qa"}
        self.assertEqual(self.documents.prepare(csv_request),{"state":"serializer_unavailable","format":"qa-csv","reason":"file_budget"})
        self.assertEqual(self.documents._consume_review({"ticket":prior["ticket"],"digest":prior["digest"],"format":prior["format"],"choice":"save_reviewed_copy"}),None)
        self.assertEqual(list(self.destination.iterdir()),[])
        self.assertEqual(self.documents.prepare({**csv_request,"receipt":"f"*32}),{"state":"unavailable"})
        markdown=self.prepare("engineering-markdown","engineering")
        agent=self.prepare_after_revoke(markdown)
        self.assertEqual(agent["preview_text"],"Review the selected private file and its exact checked details.")
        j=self.save(agent)
        markdown=self.prepare("engineering-markdown","engineering")
        self.assertEqual(markdown["preview_text"],markdown["document"])
        m=self.save(markdown)
        self.assertEqual(markdown["display"],agent["display"])
        self.assertEqual(json.loads(j.read_bytes())["typedReview"]["expectedSeats"],10)
        self.assertEqual({path.name:path.read_bytes() for path in self.root.iterdir()},before)
        self.assertEqual({p.name for p in self.destination.iterdir()},{m.name,j.name})
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.request["product"],"Reviewed invitation.md",b"Corrected context.",self.ref)
        self.assertEqual(self.documents.prepare(csv_request),{"state":"unavailable"})

    def prepare_after_revoke(self,prior):
        self.assertEqual(self.documents.cancel({"ticket":prior["ticket"]}),{"state":"cancelled"})
        return self.prepare("coding-agent-json","coding-agent")

    def test_markdown_failure_is_not_a_dependency_of_other_serializers(self):
        # Inject only in this regression test to characterize renderer
        # isolation, distinct from the real non-injected size failure above.
        from unittest.mock import patch
        with patch("engine.python.local_reviewed_contract._markdown",side_effect=ValueError("broken Markdown")):
            self.assertEqual(self.documents.prepare(self.request),
                {"state":"serializer_unavailable","format":"engineering-markdown","reason":"serializer_error"})
            self.assertEqual(self.prepare("coding-agent-json","coding-agent")["format"],"coding-agent-json")
            self.assertEqual(self.prepare("qa-csv","qa")["format"],"qa-csv")
        self.assertEqual(self.prepare("engineering-markdown","engineering")["format"],"engineering-markdown")

    def test_scope_format_receipt_and_correction_deny(self):
        for change in ({"check_receipt":"e"*32},{"baseline_receipt":"e"*32},{"receipt":"e"*32},
                       {"product":"e"*32},{"format":"gherkin"},{"audience":"investor"},
                       {"citation":{**self.citation,"start_line":1,"end_line":1}},{"executionAllowed":True}):
            self.assertEqual(self.documents.prepare({**self.request,**change}),{"state":"unavailable"})
        # Failure in one unavailable serializer does not poison other reviewed formats.
        preview=self.prepare("qa-csv","qa")
        with closing(sqlite3.connect(self.root/"evidence-v1.sqlite3")) as db:
            EvidenceStore(db).ingest(self.request["product"],"Reviewed invitation.md",b"Corrected context.",self.ref)
        info=self.destination.stat()
        self.assertEqual(self.documents.save_reviewed({"ticket":preview["ticket"],"digest":preview["digest"],
             "format":preview["format"],"choice":"save_reviewed_copy"},
             {"path":str(self.destination),"device":info.st_dev,"inode":info.st_ino}),{"state":"unavailable"})
        self.assertEqual(list(self.destination.iterdir()),[])
