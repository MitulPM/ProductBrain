from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_case_alias import action, _QUERY_SQL
from engine.python.workspace_recovery import create_backup

class AliasOwner(TestCase):
    def test_renamed_cases_explicit_alias_ambiguity_withdrawal_restart_and_denial(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"live";root.mkdir(mode=0o700)
            cases=["a"*32,"b"*32,"c"*32]
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial();body=empty["body"]
                body["cases"]=[{"id":case,"name":"Earlier plan" if i<2 else "Straße plan","condition":"Exact case "+str(i),"outcome":"Outcome"} for i,case in enumerate(cases)]
                body["active_case"]=cases[0]
                prior=drafts.save(empty["product"],empty["draft"],0,body)
                for i,case in enumerate(body["cases"]):case["name"]="Renamed plan "+str(i)
                current=drafts.save(empty["product"],empty["draft"],prior["revision"],body)
            scope={k:current[k] for k in ("product","draft","revision","receipt")}
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                ref=EvidenceStore(db).ingest(scope["product"],"Names.md",b"Earlier plan aliases.\r\n")
            locator={"reference":ref,"start_line":None,"end_line":None}
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            for i,case in enumerate(cases):
                payload={"product":scope["product"],"draft":scope["draft"],"case_id":case,
                  "draft_revision":scope["revision"],"draft_receipt":scope["receipt"],"locators":[locator],
                  "metadata":{"conditions":[{"condition":"Exact case "+str(i)}],"outcome":"Outcome",
                  "protections":{"state":"recorded","items":["No change"]},"exclusions":{"state":"none","items":[]},
                  "questions":{"state":"recorded","items":["Unknown"]},"effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                review=owner("prepare_baseline",payload)
                self.assertEqual(review["state"],"review_required",review)
                approval=owner("approve_baseline",{**payload,"choice":"approve_selected","review_digest":review["review_digest"],"attempt":str(i+1)*32})
                self.assertEqual(approval["state"],"recorded")
            original={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            self.assertEqual(action(owner,"read_case_aliases",scope),{"state":"case_aliases","rows":[]})
            intents=[]
            for i,case in enumerate(cases):
                payload={**scope,"case_id":case,"citation":locator,"reason":"Previous saved label"}
                review=action(owner,"review_case_alias",payload)
                self.assertEqual(review["state"],"alias_review",review)
                self.assertEqual(review["review"]["previous_receipt"],prior["receipt"])
                intent={**payload,"choice":"retain_alias","review_digest":review["review_digest"],"attempt":str(i+4)*32}
                denied=action(owner,"record_case_alias",{**intent,"choice":"auto"})
                self.assertEqual(denied,{"state":"unavailable"})
                self.assertEqual(action(ApprovalOwner(root,workspace_identity="1:1",session="a"*32,clock=clock),"record_case_alias",intent),{"state":"unavailable"})
                result=action(owner,"record_case_alias",intent)
                self.assertEqual(result["state"],"alias_recorded",result)
                self.assertEqual(action(owner,"record_case_alias",intent),result)
                intents.append((payload,result["receipt"]))
            fresh=ApprovalOwner(root,workspace_identity="1:1",session="a"*32,clock=clock)
            visible=action(fresh,"read_case_aliases",scope)["rows"]
            self.assertEqual({r["case_id"] for r in visible},set(cases))
            self.assertEqual({r["alias"] for r in visible},{"Earlier plan","Straße plan"})
            exact={**scope,"query":"  EARLIER   PLAN "}
            matches=action(fresh,"read_case_aliases",exact)
            self.assertEqual(matches["state"],"case_alias_matches")
            self.assertTrue(matches["ambiguous"])
            self.assertEqual({row["case_id"] for row in matches["rows"]},set(cases[:2]))
            unicode_match=action(fresh,"read_case_aliases",{**scope,"query":"STRASSE PLAN"})
            self.assertFalse(unicode_match["ambiguous"])
            self.assertEqual([row["case_id"] for row in unicode_match["rows"]],[cases[2]])
            self.assertEqual(action(fresh,"read_case_aliases",{**scope,"query":"Earlier"}),
                             {"state":"case_alias_matches","rows":[],"ambiguous":False})
            self.assertEqual(action(fresh,"read_case_aliases",{**exact,"product":"f"*32}),{"state":"unavailable"})
            self.assertEqual(action(ApprovalOwner(root,workspace_identity="foreign",session="a"*32,clock=clock),
                                    "read_case_aliases",exact),{"state":"unavailable"})
            self.assertEqual(action(fresh,"read_case_aliases",{**exact,"revision":prior["revision"],"receipt":prior["receipt"]}),
                             {"state":"unavailable"})
            with closing(sqlite3.connect(root/"case-search-aliases-v1.sqlite3")) as querydb:
                plan=querydb.execute("EXPLAIN QUERY PLAN "+_QUERY_SQL,
                    (scope["product"],scope["draft"],scope["revision"],"earlier plan")).fetchall()
                self.assertTrue(any("SEARCH aliases USING INDEX alias_scope" in row[3] and "normalized=?" in row[3] for row in plan),plan)
            self.assertEqual(action(fresh,"read_case_aliases",{**scope,"product":"f"*32}),{"state":"unavailable"})
            self.assertEqual(action(ApprovalOwner(root,workspace_identity="foreign",session="a"*32,clock=clock),"read_case_aliases",scope),{"state":"unavailable"})
            payload,receipt=intents[0]
            withdrawal={**payload,"reason":"No longer searchable","target":receipt}
            review=action(fresh,"review_case_alias_withdrawal",withdrawal)
            intent={**withdrawal,"attempt":"7"*32,"choice":"withdraw_alias","review_digest":review["review_digest"]}
            self.assertEqual(action(fresh,"withdraw_case_alias",intent)["state"],"alias_recorded")
            self.assertEqual({r["case_id"] for r in action(fresh,"read_case_aliases",scope)["rows"]},set(cases[1:]))
            self.assertEqual([r["case_id"] for r in action(fresh,"read_case_aliases",exact)["rows"]],[cases[1]])
            # A withdrawal's separately indexed target is authoritative even
            # if its normalized index metadata is deliberately corrupted.
            with closing(sqlite3.connect(root/"case-search-aliases-v1.sqlite3")) as db:
                db.execute("UPDATE aliases SET normalized='damaged' WHERE withdraws=?",(receipt,));db.commit()
                self.assertEqual(action(fresh,"read_case_aliases",exact),{"state":"unavailable"})
                db.execute("UPDATE aliases SET normalized='earlier plan' WHERE withdraws=?",(receipt,));db.commit()
            self.assertEqual([r["case_id"] for r in action(fresh,"read_case_aliases",exact)["rows"]],[cases[1]])
            self.assertEqual({n:(root/n).read_bytes() for n in original},original)
            with closing(sqlite3.connect(root/"case-search-aliases-v1.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM aliases").fetchone()[0],4)
                self.assertEqual(db.execute("SELECT withdraws FROM aliases WHERE withdraws IS NOT NULL").fetchone()[0],receipt)
            alias_file=root/"case-search-aliases-v1.sqlite3"
            sealed=alias_file.read_bytes()
            with self.assertRaisesRegex(ValueError,"Unknown, active, or unsupported workspace contents"):
                create_backup(root,Path(directory)/"backup")
            self.assertFalse((Path(directory)/"backup").exists())
            self.assertEqual(alias_file.read_bytes(),sealed)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(scope["product"],"Names.md",b"Correction.\n",ref)
            self.assertEqual(action(fresh,"read_case_aliases",scope)["rows"],[])
            self.assertEqual(action(fresh,"read_case_aliases",exact),{"state":"case_alias_matches","rows":[],"ambiguous":False})
