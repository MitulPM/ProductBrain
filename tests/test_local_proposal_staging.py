from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore


from dataclasses import replace
from engine.python.agent_reply import Binding, Session, ReplyUnavailable
from engine.python.local_implementation_packet import preview_implementation_packet
from engine.python.local_pasted_proposal import pasted_proposal
from engine.python.local_jobs import LocalJobs
from engine.python.local_proposal_staging import (ProposalStaging, compare_owner_candidate,
                                                  plan_owner_draft_adoption, read_owner_candidate,
                                                  save_owner_proposal_to_draft)


class LocalProposalStagingTests(TestCase):
    def test_staged_effect_is_scoped_and_does_not_change_accepted_baseline(self):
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
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            fields={"product":product,"case_id":case_id}
            data={**fields,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                  "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                    "conditions":[{"condition":"Next guest invite"}],
                    "outcome":"Guest comments without a paid editor seat.",
                    "protections":{"state":"recorded","items":["Existing paid editors keep access."]},
                    "exclusions":{"state":"recorded","items":["Existing guest invitations."]},
                    "questions":{"state":"recorded","items":["Earlier invite handling unresolved."]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="9"*32,clock=clock)
            query={**fields,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]}
            prepared=owner("prepare_baseline",data)
            self.assertEqual(prepared["state"],"review_required")
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            intent={**data,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32}
            fresh=ApprovalOwner(root,workspace_identity="1:1",session="a"*32,clock=clock)
            self.assertEqual(fresh("approve_baseline",intent),{"state":"review_again"})
            no_choice={**intent,"choice":"save"}
            self.assertEqual(owner("approve_baseline",no_choice),{"state":"unavailable"})
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            approved=owner("approve_baseline",intent)
            self.assertEqual(approved["state"],"recorded")
            self.assertEqual((root/"local-approvals-v1.sqlite3").stat().st_mode & 0o777,0o600)

            query={**fields,"recorded_at":"2026-12-20T17:00:00Z","effective_at":"2026-12-20T17:00:00Z"}
            accepted=owner("read_baseline",query)
            packet_request={**fields,"baseline_receipt":accepted["receipt"],"baseline_version":accepted["version"],
                            "citation":data["locators"][0], "check_receipt":None}
            exact=preview_implementation_packet(owner,packet_request)
            self.assertEqual(exact["state"],"implementation_packet")
            paste_request={"packet":packet_request,"packet_digest":exact["packet_digest"]}
            pitch={"choice":"stage_pasted_wording","outcome":"A guest can comment on one shared draft."}
            path=root/"owner-pasted-proposals-v1.sqlite3"
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertEqual(pasted_proposal(owner,drafts,paste_request),{"state":"no-pasted-proposal"})
                self.assertFalse(path.exists())
                for bad in ({**pitch,"choice":"approve_selected"},{**pitch,"outcome":"x"*1025},
                            {**pitch,"agent":"codex"}):
                    self.assertEqual(pasted_proposal(owner,drafts,paste_request,submission=bad),{"state":"unavailable"})
                self.assertEqual(pasted_proposal(owner,drafts,{**paste_request,"packet_digest":"0"*64},submission=pitch),
                                 {"state":"unavailable"})
                self.assertFalse(path.exists())
                paste=pasted_proposal(owner,drafts,paste_request,submission=pitch)
                self.assertEqual((paste["state"],paste["origin"],paste["outcome"]),
                                 ("pending-review","owner-pasted-unverified",pitch["outcome"]))
                self.assertEqual(pasted_proposal(owner,drafts,paste_request,submission=pitch),paste)
                self.assertEqual(pasted_proposal(owner,drafts,paste_request,submission={**pitch,"outcome":"Another"}),
                                 {"state":"unavailable"})
                self.assertEqual(drafts.read(product,saved["draft"])["receipt"],saved["receipt"])
                self.assertEqual(owner("read_baseline",query),accepted)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertEqual(pasted_proposal(fresh,drafts,paste_request),paste)
            with closing(sqlite3.connect(path)) as journal:
                self.assertEqual(journal.execute("SELECT count(*) FROM proposed_outcomes").fetchone(),(1,))
            basis=accepted["selection"]["basis"]
            binding=Binding(basis["incarnation"],product,saved["revision"],"f"*64,"local-fixture",(case_id,))
            session=Session(binding.workspace,product,binding.agent,frozenset({"stage-proposal"}),frozenset({case_id}),200)
            now=[100]
            eligible=[True]
            job_path=root/"proposal-test.sqlite3"
            with closing(sqlite3.connect(job_path,isolation_level=None)) as db:
                jobs=LocalJobs(db,lambda:now[0])
                def resolve(work):
                    return (binding,owner("read_baseline",query)) if eligible[0] and work=="selected" else None

                adapter=ProposalStaging(jobs,resolve,session)
                with self.assertRaises(ReplyUnavailable):
                    ProposalStaging(jobs, resolve, replace(session,effects=frozenset())).open("selected")
                adapter.open("selected")
                lease=jobs.claim("selected",20)
                frame={"work":"selected","claim":lease.fence,"packet":binding.packet,
                       "case":case_id,"outcome":"Guest can comment on the selected item only."}
                for invalid in ({"packet":"0"*64},{"case":"0"*32},{"claim":lease.fence+1},
                                {"approved":True},{"outcome":None}):
                    with self.assertRaises(ReplyUnavailable):
                        adapter.submit(session,lease,{**frame,**invalid})
                with self.assertRaises(ReplyUnavailable):
                    adapter.submit(replace(session),lease,frame)
                eligible[0]=False
                with self.assertRaises(ReplyUnavailable):
                    adapter.submit(session,lease,frame)
                eligible[0]=True
                self.assertIsNone(jobs.recover("selected"))
                first=adapter.submit(session,lease,frame)
                self.assertEqual(first["state"],"pending-review")
                self.assertEqual(adapter.submit(session,lease,frame),first)
                self.assertEqual(db.execute("SELECT count(*) FROM results").fetchone(),(1,))
                self.assertEqual(owner("read_baseline",query),accepted)
                self.assertNotEqual(accepted["selection"]["metadata"]["outcome"],frame["outcome"])
                with self.assertRaises(ReplyUnavailable):
                    adapter.submit(session,lease,{**frame,"outcome":"Change a pending outcome."})
                with closing(sqlite3.connect(job_path,isolation_level=None)) as reopened:
                    read_jobs=LocalJobs(reopened,lambda:now[0])
                    self.assertEqual(read_owner_candidate(read_jobs,resolve,"selected"),
                                     {"state":"pending-review","candidate":{"outcome":frame["outcome"]}})
                    self.assertEqual(read_owner_candidate(read_jobs,resolve,"other"),{"state":"unavailable"})
                    before=job_path.read_bytes()
                    def resolve_once(work):
                        if observations:
                            self.fail("A comparison mixed separate owner snapshots.")
                        observations.append(work)
                        return resolve(work)
                    observations=[]
                    compared=compare_owner_candidate(read_jobs,resolve_once,"selected")
                    self.assertEqual(observations,["selected"])
                    self.assertEqual(compared,{"state":"pending-proposal-comparison",
                        "approved":{"version":1,"outcome":accepted["selection"]["metadata"]["outcome"],
                                    "conditions":[{"condition":"Next guest invite"}]},
                        "proposal":{"status":"not-approved","outcome":frame["outcome"]},
                        "wording":"changed",
                        "protections":{"owner_state":"recorded","owner_items":["Existing paid editors keep access."],
                                       "proposal_preservation":"unverified"},
                        "exclusions":{"owner_state":"recorded","owner_items":["Existing guest invitations."],
                                      "proposal_applicability":"unverified"},
                        "questions":{"owner_state":"recorded","owner_items":["Earlier invite handling unresolved."],
                                     "proposal_resolution":"unverified"}})
                    self.assertEqual(compare_owner_candidate(read_jobs,resolve,"other"),{"state":"unavailable"})
                    for secret in (binding.packet,binding.agent,product,case_id,approved["receipt"],first["receipt"]):
                        self.assertNotIn(secret,repr(compared))
                    self.assertEqual(job_path.read_bytes(),before)
                    def read_saved():
                        with closing(DraftStore(root/"drafts-v1.sqlite3")) as current:
                            return current.read(product,saved["draft"])
                    unchanged_head=read_saved()
                    review=plan_owner_draft_adoption(read_jobs,resolve,"selected",read_saved)
                    self.assertEqual(review["state"],"draft-review-required")
                    self.assertEqual(read_saved(),unchanged_head)
                    for choice,digest in ((None,review["review_digest"]),("approve",review["review_digest"]),
                                          ("use_proposal_in_draft","0"*64)):
                        self.assertEqual(plan_owner_draft_adoption(read_jobs,resolve,"selected",read_saved,
                            review_choice=choice,review_digest=digest),{"state":"unavailable"})
                    selection=plan_owner_draft_adoption(read_jobs,resolve,"selected",read_saved,
                        review_choice="use_proposal_in_draft",review_digest=review["review_digest"])
                    self.assertEqual(selection["state"],"draft-save-selection")
                    self.assertEqual(selection["expected"],{k:unchanged_head[k] for k in ("product","draft","revision","receipt")})
                    expected_body={**unchanged_head["body"],
                        "cases":[{**c,"outcome":frame["outcome"]} if c["id"]==case_id else c for c in unchanged_head["body"]["cases"]]}
                    self.assertEqual(selection["body"],expected_body)
                    self.assertEqual(plan_owner_draft_adoption(read_jobs,resolve,"selected",
                        lambda:{**unchanged_head,"revision":unchanged_head["revision"]+1},
                        review_choice="use_proposal_in_draft",review_digest=review["review_digest"]),{"state":"unavailable"})
                    self.assertEqual(read_saved(),unchanged_head)
                    self.assertEqual(owner("read_baseline",query),accepted)
                    self.assertEqual(read_owner_candidate(read_jobs,lambda work:None,"selected"),{"state":"unavailable"})
                    changed=(("packet","a"*64),("product","0"*32),("revision",binding.revision+1),
                             ("cases",("0"*32,)))
                    for field,value in changed:
                        with self.subTest(field=field):
                            self.assertEqual(read_owner_candidate(read_jobs,
                                lambda work:(replace(binding,**{field:value}),accepted),"selected"),
                                {"state":"unavailable"})
                    for altered in ({**accepted,"receipt":"0"*32},{**accepted,"version":accepted["version"]+1}):
                        self.assertEqual(read_owner_candidate(read_jobs,lambda work:(binding,altered),"selected"),
                                         {"state":"unavailable"})
                    restarted_session=replace(session)
                    restarted=ProposalStaging(read_jobs,resolve,restarted_session)
                    with self.assertRaises(ReplyUnavailable):
                        restarted.submit(restarted_session,lease,frame)

                with closing(sqlite3.connect(root/"unchanged-proposal.sqlite3",isolation_level=None)) as other_db:
                    other_jobs=LocalJobs(other_db,lambda:now[0])
                    same=ProposalStaging(other_jobs,resolve,session)
                    same.open("selected")
                    other_claim=other_jobs.claim("selected",20)
                    same.submit(session,other_claim,{**frame,"claim":other_claim.fence,
                        "outcome":accepted["selection"]["metadata"]["outcome"]})
                    unchanged=compare_owner_candidate(other_jobs,resolve,"selected")
                    self.assertEqual(unchanged["wording"],"unchanged")
                    self.assertEqual(unchanged["proposal"]["status"],"not-approved")
                    self.assertEqual(unchanged["protections"]["proposal_preservation"],"unverified")
                    self.assertEqual(unchanged["exclusions"]["proposal_applicability"],"unverified")
                    self.assertEqual(owner("read_baseline",query),accepted)

                with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                    choice = {"choice":"use_proposal_in_draft","review_digest":review["review_digest"]}
                    for request in ({**choice, "choice":"approve"}, {**choice, "review_digest":"0"*64},
                                    {**choice, "body":expected_body}):
                        self.assertEqual(save_owner_proposal_to_draft(jobs,resolve,"selected",drafts,request),
                                         {"state":"unavailable"})
                    self.assertEqual(save_owner_proposal_to_draft(jobs,resolve,"other",drafts,choice),
                                     {"state":"unavailable"})
                    self.assertEqual(drafts.read(product,saved["draft"]),unchanged_head)
                    adoption=save_owner_proposal_to_draft(jobs,resolve,"selected",drafts,choice)
                    self.assertEqual(adoption["state"],"saved-to-draft")
                    after=adoption["draft"]
                    self.assertEqual(after["revision"],saved["revision"]+1)
                    self.assertEqual(drafts.read(product,saved["draft"])["body"],expected_body)
                    self.assertEqual(owner("read_baseline",query),accepted)
                    self.assertEqual(save_owner_proposal_to_draft(jobs,resolve,"selected",drafts,choice),
                                     {"state":"unavailable"})
                with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                    self.assertEqual(drafts.read(product,saved["draft"])["receipt"],after["receipt"])
                    self.assertEqual(save_owner_proposal_to_draft(jobs,resolve,"selected",drafts,choice),
                                     {"state":"unavailable"})

                with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as source_db:
                    EvidenceStore(source_db).ingest(product,"Invitations.md",b"Explicit correction.",ref)
                self.assertEqual(owner("read_baseline",query)["state"],"needs_review")
                with closing(DraftStore(root/"drafts-v1.sqlite3")) as current:
                    self.assertEqual(pasted_proposal(owner,current,paste_request),{"state":"unavailable"})
                self.assertEqual(read_owner_candidate(jobs,resolve,"selected"),{"state":"unavailable"})
                self.assertEqual(compare_owner_candidate(jobs,resolve,"selected"),{"state":"unavailable"})
                with self.assertRaises(ReplyUnavailable):
                    adapter.submit(session,lease,frame)
                self.assertEqual(db.execute("SELECT count(*) FROM results").fetchone(),(1,))
                now[0]=120
                with self.assertRaises(ReplyUnavailable):
                    adapter.submit(session,lease,frame)
            self.assertEqual(owner("recover_baseline_receipt",{**fields,"attempt":intent["attempt"]}),approved)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                self.assertEqual(drafts.read(product,saved["draft"],saved["revision"])["receipt"],saved["receipt"])
