from base64 import b64encode
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.local_case_alias import action as alias
from engine.python.overview_api import action as overview
from engine.python.workspace_lock import own_workspace
from engine.python.workspace_ipc import owner_identity


class LocalCaseBrowse(TestCase):
    def test_real_fifty_case_bound_exact_alias_detail_correction_and_scope(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"live";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owned=f"/proc/self/fd/{fd}"
                owner=ApprovalOwner(owned,workspace_identity=owner_identity(fd).workspace,session="9"*32,
                                    clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
                empty=draft(owned,"read_draft",None)["record"]
                query={"scope":"current-case-browse","request":"f"*32,"product":empty["product"],"query":""}
                def read(**change):return overview(owned,{**query,**change},approval_owner=owner)
                self.assertEqual(read()["rows"],[])
                ids=[format(i+1,"032x") for i in range(50)]
                cases=[{"id":v,"name":"Noise" if i==0 else "Noise %02d"%i if i<=26 else "Unrelated %02d"%i,
                        "condition":"Exact guest condition","outcome":"Comment without another paid seat"} for i,v in enumerate(ids)]
                body={"title":"Disposable store","active_case":ids[0],"cases":cases}
                prior=draft(owned,"save_draft",{"revision":0,"body":body})
                self.assertEqual(prior["state"],"saved")
                cases[0]["name"]="AAA target"
                current=draft(owned,"save_draft",{"revision":prior["revision"],"body":body})
                scope={k:current[k] for k in ("product","draft","revision","receipt")}
                self.assertEqual(len(read()["rows"]),50)
                self.assertEqual(len(read(query="NOISE")["rows"]),26)
                self.assertEqual(read(query="noise")["rows"],read(query=" NOISE ")["rows"])
                self.assertEqual(read(product="f"*32),{"state":"unavailable"})
                self.assertEqual(overview(owned,query),{"state":"unavailable"})
                extra=overview(owned,{**query,"cohort":"fabricated"},approval_owner=owner)
                self.assertEqual(extra,{"state":"unavailable"})
                ref=evidence(owned,"add_evidence",{"caption":"Browse.md","bytes":b64encode(b"Not selected.\r\nExact guest evidence.\r\n").decode(),"replaces":None})["reference"]
                cite={"reference":ref,"start_line":2,"end_line":2}
                payload={"product":scope["product"],"draft":scope["draft"],"case_id":ids[0],"draft_revision":scope["revision"],"draft_receipt":scope["receipt"],"locators":[cite],
                         "metadata":{"conditions":[{"condition":"Exact guest condition"}],"outcome":"Comment without another paid seat","protections":{"state":"recorded","items":["No paid-seat increase"]},"exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},"effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                review=owner("prepare_baseline",payload);self.assertEqual(review["state"],"review_required")
                stored=owner("approve_baseline",{**payload,"choice":"approve_selected","review_digest":review["review_digest"],"attempt":"1"*32});self.assertEqual(stored["state"],"recorded")
                data={**scope,"case_id":ids[0],"citation":cite,"reason":"Reviewed former name"}
                review=alias(owner,"review_case_alias",data);self.assertEqual(review["state"],"alias_review")
                self.assertEqual(alias(owner,"record_case_alias",{**data,"choice":"retain_alias","review_digest":review["review_digest"],"attempt":"2"*32})["state"],"alias_recorded")
                before={p:p.read_bytes() for p in root.glob("*.sqlite3")}
                found=read(query="NOISE")
                self.assertEqual(len(found["rows"]),27)
                self.assertEqual(found["rows"][0],{"id":ids[0],"name":"AAA target","alias":"Noise"})
                self.assertNotEqual(found["snapshot"],read(query="Noise")["snapshot"])
                self.assertEqual(found,read(query="NOISE"))
                self.assertEqual(len(read(query="Nois")["rows"]),26) # alias requires exact normalized match
                def detail(case=ids[0],**changes):
                    return overview(owned,{"scope":"current-case-browse-detail","request":"a"*32,**scope,"case_id":case,**changes},approval_owner=owner)
                accepted=detail();self.assertEqual(accepted["state"],"saved_case_detail")
                self.assertEqual(accepted["review"]["receipt"],stored["receipt"])
                self.assertEqual(accepted["review"]["citations"][0]["digest"],sha256(b"Exact guest evidence.\r\n").hexdigest())
                self.assertEqual(detail(ids[48])["review"]["state"],"unknown")
                self.assertEqual(detail("a"*32),{"state":"unavailable"})
                self.assertEqual(detail(receipt=prior["receipt"]),{"state":"unavailable"})
                self.assertEqual({p:p.read_bytes() for p in root.glob("*.sqlite3")},before)
                # Source correction arriving between alias query and recheck cannot
                # expose the old result. The actual correction is durable evidence.
                original=alias;calls=[]
                def race(*args):
                    calls.append(True)
                    if len(calls)==2:evidence(owned,"add_evidence",{"caption":"Browse.md","bytes":b64encode(b"Correction.\r\n").decode(),"replaces":ref})
                    return original(*args)
                with patch("engine.python.local_case_browse.aliases",race):
                    self.assertEqual(read(query="NOISE"),{"state":"unavailable"})
                self.assertEqual(len(calls),2)
                self.assertEqual(len(read(query="NOISE")["rows"]),26)
                stale=detail()["review"]
                self.assertEqual(stale["state"],"needs_review");self.assertNotIn("outcome",stale);self.assertNotIn("citations",stale)
                moved=Path(directory)/"old";root.rename(moved);root.mkdir(mode=0o700)
                replacement=draft(root,"read_draft",None)["record"]
                self.assertEqual(read()["product"],current["product"])
                self.assertEqual(read(product=replacement["product"]),{"state":"unavailable"})
