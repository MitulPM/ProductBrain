"""Real disposable canary operations, not ProductBrain's installed proof intake."""
from base64 import b64encode
from contextlib import closing
from datetime import datetime,timezone
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import time_ns
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest import TestCase

from engine.python.implementation_evidence import (Artifact, CatalogAssertion, Collector, ImplementationEvidence,
    Observation, ObservationRecord, SourceFacts, install_evidence_schema)
from engine.python.approved_build_target import ObservedBuild, ReviewedChecks, bind
from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_api import action as evidence_action
from engine.python.outcome_evaluation import ProofRule
from engine.python.local_build_evaluation import verify_selected_build
from engine.python.observed_build_registry import ObservedBuildRegistry
from engine.python.build_verification_journal import BuildVerificationJournal
from engine.python.build_report_owner import read_build_reports,REPORTS

BUILD = """import sqlite3, sys
from time import time_ns
from hashlib import sha256
from pathlib import Path
from base64 import b64encode
from contextlib import closing
from datetime import datetime,timezone
with closing(sqlite3.connect(sys.argv[1])) as db, db:
    db.execute("CREATE TABLE build(digest TEXT, environment TEXT, run TEXT, observed_at INTEGER)")
    db.execute("INSERT INTO build VALUES (?, ?, ?, ?)", (sha256(Path(__file__).read_bytes()).hexdigest(), 'canary-'+sys.platform, sys.argv[2], time_ns()//1_000_000))
    db.execute("CREATE TABLE guest_comment(id TEXT PRIMARY KEY, comment TEXT)")
    db.execute("CREATE TABLE billing(paid_seats INTEGER)")
    db.execute("INSERT INTO billing VALUES (10)")
    db.execute("INSERT INTO guest_comment VALUES ('invite-next', 'A real write in the disposable canary')")
    db.execute("UPDATE billing SET paid_seats=paid_seats+?", (SEAT_DELTA,))
"""
INTERACTION=ProofRule("machine_checked","comment-readback","interaction-record")
BILLING=ProofRule("machine_checked","billing-readback","seat-record")


def observe(database, target, observed):
    # The observer opens persisted state read-only, independently of the
    # application command and its output. Wrong build/env produces no proof.
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        pinned=db.execute("SELECT digest,environment,run,observed_at FROM build").fetchone()
        if pinned is None or pinned[:3]!=(target.build,observed.environment,observed.run):
            return ()
        comment=db.execute("SELECT comment FROM guest_comment WHERE id='invite-next'").fetchone()
        seat=db.execute("SELECT paid_seats FROM billing").fetchone()
    digest=sha256(database.read_bytes()).hexdigest()
    recorded_at=time_ns()//1_000_000
    def record(identity,value,unit,rule):
        return ObservationRecord(target,identity,value,unit,pinned[3],recorded_at,rule.method,
            Artifact(f"{digest}:{identity}#artifact",digest,None,None),"machine_checked","canary-observer",
            rule.modality,f"{target.build}:{identity}","disposable-canary")
    return (record("comment",comment is not None,"boolean",INTERACTION),
            record("billing",seat[0],"seats",BILLING))



def canary_measure(root,delta):
    artifact=root/f"canary-{delta}.py"
    artifact.write_text(f"SEAT_DELTA = {delta}\n"+BUILD)
    digest=sha256(artifact.read_bytes()).hexdigest()
    database=root/f"canary-{delta}.sqlite"
    run=ObservedBuild(digest,"canary-"+sys.platform,uuid4().hex,time_ns()//1_000_000)
    subprocess.run([sys.executable,str(artifact),str(database),run.run],check=True,timeout=5,cwd=root)
    TestCase().assertEqual(digest,sha256(artifact.read_bytes()).hexdigest())
    return run,lambda target,selected:observe(database,target,selected)


def pilot_measure(root,delta):
    from disposable_pilot_adapter import run_known_pilot, observe_known_pilot
    run,bundle=run_known_pilot(root,delta)
    def read(target,selected):
        result=observe_known_pilot(bundle,target,selected,run)
        if result:
            for altered in (replace(bundle,archive=bundle.archive+b"wrong artifact"),
                            replace(bundle,snapshot=bundle.snapshot+b"wrong state")):
                TestCase().assertEqual(observe_known_pilot(altered,target,selected,run),())
        return result
    return run,read


def run_disposable_canaries(root,owner,fields,check_receipt,*,frozen_pilot=False,include_missing=False):
    """Trusted qualification harness only; never expose as a product action."""
    self=TestCase()
    observed={}
    product,case_id=fields["product"],fields["case_id"]
    now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
    recorded=approved=owner("read_baseline",{**fields,"recorded_at":now,"effective_at":now})
    self.assertEqual(approved["state"],"accepted")
    check_owner=CheckReviewOwner(owner)
    checked=check_owner("read_build_checks",{**fields,"baseline_receipt":recorded["receipt"],"check_receipt":check_receipt})
    self.assertEqual(checked["state"],"reviewed_checks")
    self.assertEqual((checked["expected_comment"],checked["expected_seats"]),(True,10))
    reviewed=ReviewedChecks(**{key:value for key,value in checked.items() if key!="state"})
    ledger_file=root/"measured-runs.sqlite3"
    saved_runs={}
    without_billing=set()
    scenarios=[(1,False),(0,False)]+([(0,True)] if include_missing else [])
    for delta,withhold in scenarios:
        observation_root=root/"missing-billing-canary" if withhold else root
        if withhold: observation_root.mkdir(mode=0o700)
        run,read=(pilot_measure if frozen_pilot else canary_measure)(observation_root,delta)
        target,expected=bind(approved,reviewed,run)
        observations=read(target,run)
        self.assertEqual(read(replace(target,build="b"*64),run),())
        self.assertEqual(read(target,replace(run,environment="another-env")),())
        self.assertEqual(read(target,replace(run,run=uuid4().hex)),())
        saved_runs[target]=(run,read,observations,expected)
        if withhold: without_billing.add(run.run)

    token=object()
    def authorize(_db,current,target):
        return Collector(target,"disposable-pilot-observer" if frozen_pilot else "canary-observer",
            "machine_checked",True,True) if current is token and target in saved_runs else None
    def assertion(_db,target,key):
        if target not in saved_runs:return None
        run,_,_,expect=saved_runs[target]
        planned=next((item for item in expect if item.id==key),None)
        return CatalogAssertion(target,key,run.built_at,planned.unit,type(planned.expected)) if planned else None
    def live_samples(target):
        run,read,original,_=saved_runs[target]
        measured=read(target,run)
        # Pin both the persisted test run and its original sealed artifacts.
        return [r for r in original if any((c.assertion,c.value,c.source)==(r.assertion,r.value,r.source) for c in measured)]
    def source(_db,collector,artifact):
        row=next((r for r in live_samples(collector.target) if r.source==artifact),None)
        return SourceFacts(row.target,row.assertion,row.source,row.origin,row.producer,row.method,row.modality) if row else None
    def matches(_db,collector,data,facts):
        return any((row.assertion,row.value,row.unit,row.observed_at,row.method,row.source)==
            (data.assertion,data.value,data.unit,data.observed_at,data.method,data.source) and row.origin==facts.origin
            for row in live_samples(collector.target))
    def ledger(connection):
        return ImplementationEvidence(connection,authorize,assertion,source,matches,
            lambda:time_ns()//1_000_000,enabled=True)
    registry_file=root/"selected-runs.sqlite3"
    def registry(connection):
        return ObservedBuildRegistry(connection,active=lambda p,c:owner("read_baseline",{
            **fields,"recorded_at":now,"effective_at":now}) if (p,c)==(product,case_id) else None,
            reviewed=lambda p,c,b,r: reviewed if (p,c,b,r)==(product,case_id,recorded["receipt"],
                checked["check_receipt"]) and check_owner("read_build_checks",{**fields,
                "baseline_receipt":b,"check_receipt":r})==checked else None,
            runner=lambda key:next((item[0] for item in saved_runs.values() if item[0].run==key),None))
    def selected(run):
        return (product,case_id,recorded["receipt"],checked["check_receipt"],run.run)
    def check(reg,run,store):
        return verify_selected_build(selected(run),live=reg.read_live,
            admitted=lambda scope:store.read_snapshot(token,scope),
            now=lambda:time_ns()//1_000_000)


    with closing(sqlite3.connect(registry_file)) as registry_db, closing(sqlite3.connect(ledger_file)) as connection:
        install_evidence_schema(connection)
        store=ledger(connection)
        reg=registry(registry_db)
        for target,(run,database,rows,_) in saved_runs.items():
            def record(row):
                return Observation(target,row.assertion,row.value,row.unit,row.observed_at,row.method,row.source)
            comment,seats=rows
            self.assertEqual(check(reg,run,store)["state"],"unverified")
            with self.assertRaises(ValueError):
                reg.register_from_owner(selected(run),choice="automatic")
            self.assertEqual(reg.register_from_owner(selected(run),choice="register_measured_run"),"recorded")
            self.assertEqual(reg.register_from_owner(selected(run),choice="register_measured_run"),"recorded")
            self.assertIsNone(reg.read_live((*selected(run)[:4],uuid4().hex)))
            self.assertEqual(store.attach(token,record(comment))["state"],"attached")
            absent=check(reg,run,store)
            self.assertEqual({r["id"]:r["status"] for r in absent["checks"]}["billing"],"missing")
            if run.run in without_billing:
                continue
            # A caller-provided expected-looking count cannot become a measurement.
            fabricated=replace(record(seats),value=999)
            self.assertNotEqual(store.attach(token,fabricated)["state"],"attached")
            self.assertEqual(store.attach(token,record(seats))["state"],"attached")
            self.assertEqual(store.attach(token,record(seats)),{"state":"duplicate"})

    with closing(sqlite3.connect(registry_file)) as registry_db, closing(sqlite3.connect(ledger_file)) as reopened:
        reg=registry(registry_db)
        store=ledger(reopened)
        for target,(run,database,rows,_) in saved_runs.items():
            result=check(reg,run,store)
            final={c["id"]:c for c in result["checks"]}
            measured=rows[1].value
            self.assertEqual(final["comment"]["status"],"pass")
            if run.run in without_billing:
                self.assertEqual(final["billing"]["status"],"missing")
                self.assertEqual(final["billing"]["evidence"],[])
                self.assertFalse(result["all_pass"])
                continue
            self.assertEqual(final["billing"]["status"],"mismatch" if measured==11 else "pass")
            self.assertEqual(final["billing"]["evidence"][0]["value"],measured)
            self.assertEqual(result["all_pass"],measured==10)
            self.assertEqual(result["approval_receipt"],recorded["receipt"])
            self.assertEqual(result["check_receipt"],checked["check_receipt"])
            observed[measured-10]=final["billing"]["status"]
    self.assertEqual(observed,{1:"mismatch",0:"pass"})
    journal_file=root/REPORTS
    journal_file.touch(mode=0o600)
    receipts={}
    with closing(sqlite3.connect(journal_file)) as journal_db, closing(sqlite3.connect(registry_file)) as registry_db, closing(sqlite3.connect(ledger_file)) as evidence_db:
        reg,observations_store=registry(registry_db),ledger(evidence_db)
        journal=BuildVerificationJournal(journal_db,live=reg.read_live,
            admitted=lambda target:observations_store.read_snapshot(token,target),
            clock=lambda:time_ns()//1_000_000)
        for _,(run,_,rows,_) in saved_runs.items():
            scope=selected(run)
            self.assertEqual(journal.read_current(scope),{"state":"unavailable"})
            with self.assertRaises(ValueError):
                journal.record(scope,choice="automatic")
            receipt=journal.record(scope,choice="record_observed_verification")
            self.assertEqual(journal.record(scope,choice="record_observed_verification"),receipt)
            receipts[run.run]=receipt
    with closing(sqlite3.connect(journal_file)) as journal_db, closing(sqlite3.connect(registry_file)) as registry_db, closing(sqlite3.connect(ledger_file)) as evidence_db:
        reg,observations_store=registry(registry_db),ledger(evidence_db)
        journal=BuildVerificationJournal(journal_db,live=reg.read_live,
            admitted=lambda target:observations_store.read_snapshot(token,target),
            clock=lambda:time_ns()//1_000_000)
        for _,(run,_,rows,_) in saved_runs.items():
            result=journal.read_current(selected(run))
            self.assertEqual(result["receipt"],receipts[run.run]["receipt"])
            self.assertEqual(result["report"]["all_pass"],rows[1].value==10 and run.run not in without_billing)
            self.assertFalse(result["freshly_verified"])
            self.assertEqual(journal.read_current((*selected(run)[:4],uuid4().hex)),{"state":"unavailable"})

    request={**fields,"baseline_receipt":recorded["receipt"],"check_receipt":checked["check_receipt"]}
    reports=read_build_reports(check_owner,request)
    self.assertEqual(reports["state"],"build_reports")
    self.assertEqual(len(reports["runs"]),2+len(without_billing))
    for summary in reports["runs"]:
        if summary["run"] in without_billing:
            checks={item["id"]:item for item in summary["checks"]}
            self.assertEqual(checks["billing"]["status"],"missing")
            self.assertEqual(checks["billing"]["observations"],[])
            self.assertFalse(checks["billing"]["more_observations"])
            self.assertEqual(checks["comment"]["status"],"pass")
            self.assertFalse(summary["all_pass"])
            self.assertEqual(summary["receipt"],receipts[summary["run"]]["receipt"])
    by_count={next(item for item in summary["checks"] if item["id"]=="billing")["observations"][0]["value"]:
              summary["all_pass"] for summary in reports["runs"] if summary["run"] not in without_billing}
    self.assertEqual(by_count,{11:False,10:True})
    self.assertEqual(read_build_reports(check_owner,{**request,"check_receipt":uuid4().hex}),{"state":"unavailable"})
    return reports

class ObservedGuestAndBilling(TestCase):
    def test_observed_seat_increase_cannot_hide_behind_a_working_comment(self):
        self._verify_builds(frozen_pilot=False)

    def test_frozen_product_build_proof_cannot_hide_a_seat_increase(self):
        self._verify_builds(frozen_pilot=True)

    def test_missing_billing_proof_survives_journal_and_owner_restart(self):
        self._verify_builds(frozen_pilot=True,include_missing=True)

    def _verify_builds(self,*,frozen_pilot,include_missing=False):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                baseline=drafts.initial()
                product,draft=baseline["product"],baseline["draft"]
                case_id=baseline["body"]["active_case"]
                case={"id":case_id,"name":"Guest comments","condition":"Next invite",
                      "outcome":"Guest can comment without adding a seat."}
                saved=drafts.save(product,draft,0,{**baseline["body"],"cases":[case]})
            attached=evidence_action(root,"add_evidence",{"caption":"Guest access.md",
                "bytes":b64encode(b"Guest comments are allowed.\r\nDo not increase paid seats.\r\n").decode("ascii"),"replaces":None})
            reference=attached["reference"]
            owner=ApprovalOwner(root,workspace_identity="disposable-build:test-owned",session=uuid4().hex)
            fields={"product":product,"case_id":case_id}
            baseline_request={**fields,"draft":draft,"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                "locators":[{"reference":reference,"start_line":2,"end_line":2}],"metadata":{
                  "conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                  "protections":{"state":"recorded","items":["The existing paid-seat count stays unchanged."]},
                  "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                  "effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
            prepared=owner("prepare_baseline",baseline_request)
            recorded=owner("approve_baseline",{**baseline_request,"choice":"approve_selected","attempt":uuid4().hex,
                "review_digest":prepared["review_digest"]})
            self.assertEqual(recorded["state"],"recorded")
            now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
            approved=owner("read_baseline",{**fields,"recorded_at":now,"effective_at":now})
            check_owner=CheckReviewOwner(owner)
            check_request={**fields,"baseline_receipt":recorded["receipt"],"expected_comment":True,"expected_seats":10}
            check_preview=check_owner("prepare_build_checks",check_request)
            checked=check_owner("approve_build_checks",{**check_request,"choice":"approve_checks","attempt":uuid4().hex,
                       "review_digest":check_preview["review_digest"]})
            self.assertEqual(checked["state"],"reviewed_checks")
            self.assertEqual(check_owner("read_build_checks",{**fields,"baseline_receipt":recorded["receipt"],
                                                              "check_receipt":checked["check_receipt"]}),checked)
            result=run_disposable_canaries(root,owner,fields,checked["check_receipt"],frozen_pilot=frozen_pilot,
                                           include_missing=include_missing)
            self.assertEqual(len(result["runs"]),3 if include_missing else 2)
            if include_missing:
                reopened=ApprovalOwner(root,workspace_identity="disposable-build:test-owned",session=uuid4().hex)
                request={**fields,"baseline_receipt":recorded["receipt"],"check_receipt":checked["check_receipt"]}
                self.assertEqual(read_build_reports(CheckReviewOwner(reopened),request),result)
