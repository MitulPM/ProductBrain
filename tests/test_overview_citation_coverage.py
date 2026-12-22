from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.overview_api import action as overview


class OverviewCitationCoverageTest(TestCase):
    def test_counts_only_distinct_validated_passages_in_selected_approval(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case_id="c"*32
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial()
                body=empty["body"]
                body["cases"].append({"id":case_id,"name":"Invitation behavior","condition":"Next guest invite",
                                      "outcome":"Guest comments without a paid editor seat."})
                body["active_case"]=case_id
                saved=drafts.save(empty["product"],empty["draft"],0,body)
            product=saved["product"]
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                source=EvidenceStore(db)
                ref=source.ingest(product,"Invitations.md",b"Policy\r\nExisting paid editors keep access.\r\n")
                source.ingest(product,"Unrelated.md",b"Unrelated retained context.\n")
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            fields={"product":product,"case_id":case_id}
            data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                  "locators":[{"reference":ref,"start_line":2,"end_line":2},
                              {"reference":ref,"start_line":1,"end_line":1}],"metadata":{
                    "conditions":[{"condition":"Next guest invite"}],
                    "outcome":"Guest comments without a paid editor seat.",
                    "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                    "exclusions":{"state":"recorded","items":["Existing guest invitations."]},
                    "questions":{"state":"recorded","items":["Earlier invite handling unresolved."]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            overview_request={"scope":"current","request":"a"*32}
            prepared=owner("prepare_baseline",data)
            approval=owner("approve_baseline",{**data,"choice":"approve_selected",
                "review_digest":prepared["review_digest"],"attempt":"1"*32})
            self.assertEqual(approval["state"],"recorded")
            unchanged={path:path.read_bytes() for path in root.glob("*.sqlite3")}
            coverage_query={**overview_request,"scope":"current-citation-coverage"}
            legacy=overview(root,overview_request,approval_owner=owner)
            enhanced=overview(root,coverage_query,approval_owner=owner)
            self.assertNotIn("citation_coverage",legacy)
            self.assertEqual(enhanced["citation_coverage"],{"state":"verified","passages":2})
            self.assertEqual({**{key:value for key,value in enhanced.items() if key!="citation_coverage"},
                              "scope":"current"},legacy)
            self.assertEqual(owner("prepare_baseline",{**data,"locators":[data["locators"][0]]*2}),
                             {"state":"unavailable"})
            self.assertEqual(overview(root,coverage_query)["citation_coverage"],{"state":"not_checked"})
            self.assertEqual({path:path.read_bytes() for path in root.glob("*.sqlite3")},unchanged)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(product,"Invitations.md",b"Correction: review.\n",ref)
            self.assertEqual(overview(root,coverage_query,approval_owner=owner)["citation_coverage"],
                             {"state":"needs_review"})
