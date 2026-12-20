"""Sealed fictional PRB-061–063 replay. No workspace, live CI, approval or delivery."""

from contextlib import closing
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .correction_loop import Evaluation, RepairScope, present, preview_correction, replacement
    from .implementation_evidence import (
        Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, SourceFacts, Target,
        install_evidence_schema,
    )
    from .local_jobs import JobUnavailable, LocalJobs
    from .outcome_evaluation import Coverage, ExpectedAssertion, ProofRule, evaluate
else:
    from correction_loop import Evaluation, RepairScope, present, preview_correction, replacement
    from implementation_evidence import (
        Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, SourceFacts, Target,
        install_evidence_schema,
    )
    from local_jobs import JobUnavailable, LocalJobs
    from outcome_evaluation import Coverage, ExpectedAssertion, ProofRule, evaluate

_B12 = Target("fixture-workspace","fixture-firline","a"*64,"guest-comments","build-12","offline-linux")
_B13 = replace(_B12,build="build-13")
_SCOPE = RepairScope(_B12.workspace,_B12.product,_B12.decision_hash,_B12.case,"seats",_B12.environment)
_OWNER, _AGENT, _CHECKER = object(), object(), object()
_INVARIANT = "Guest comments must not add a paid seat."
_START = {_B12:100,_B13:200}
_PASSES = ("pass","mismatch","missing","stale","conflicting")


def _wire(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")


def _sha(raw):
    return sha256(raw).hexdigest()


def _blocked(call):
    try:
        call()
    except JobUnavailable:
        return True
    return False


class _Run:
    def __init__(self):
        self.artifacts = {}
        self.independently_checked = set()
        self.now = 145

    def add_source(self, target, assertion, name, raw, *, modality, method, value,
                   producer="fixture-reporter", independently_checked=False):
        source = Artifact(name + "#text",_sha(raw),1,1)
        facts = SourceFacts(target,assertion,source,name,producer,method,modality)
        observation = Observation(target,assertion,value,"seats" if assertion=="seats" else "boolean",
                                  self.now-5,method,source)
        self.artifacts[source.reference] = (facts,raw)
        if independently_checked:
            self.independently_checked.add(observation)
        return observation

    def ledger(self, db, *, enabled=True):
        def authority(conn, credential, target):
            if not conn.in_transaction or target not in _START:
                return None
            if credential is _OWNER:
                return Collector(target,"fixture-owner","manual",True,True)
            if credential is _CHECKER:
                return Collector(target,"fixture-independent-checker","machine_checked",True,True)
            if credential is _AGENT:
                return Collector(target,"fixture-agent","agent_reported",True,True)
            return None

        def catalogue(conn, target, assertion):
            if not conn.in_transaction or target not in _START or assertion not in ("comments","seats"):
                return None
            return CatalogAssertion(target,assertion,_START[target],
                                    "seats" if assertion=="seats" else "boolean",int if assertion=="seats" else bool)

        def source(conn, collector, artifact):
            if not conn.in_transaction or artifact.reference not in self.artifacts:
                return None
            facts, raw = self.artifacts[artifact.reference]
            if facts.artifact != artifact or _sha(raw) != artifact.digest or collector.target != facts.target:
                return None
            return facts

        return ImplementationEvidence(db,authority,catalogue,source,
            lambda conn,collector,observation,facts: conn.in_transaction and observation in self.independently_checked,
            lambda:self.now,enabled=enabled)

    def evaluate(self, ledger, target):
        snapshot = ledger.read_snapshot(_OWNER,target)
        admitted = snapshot.records
        assertions = (
            ExpectedAssertion(target,"comments",True,"boolean","interaction",60,
                              (ProofRule("manual","walkthrough","screenshot"),)),
            ExpectedAssertion(target,"seats",10,"seats","billing",60,
                              (ProofRule("machine_checked","seat-check","seat-record"),)),
        )
        result = evaluate(target,assertions,admitted,Coverage.from_snapshot(snapshot),
                          built_at=_START[target],now=self.now,authorized=admitted.__contains__)
        return result, {row["id"]:row for row in result["checks"]}

    def preserve(self, db, target, comparison, *, previous=None):
        report, checks = comparison
        seats = checks["seats"]
        proof = [item["source"]["reference"] for item in seats["evidence"]]
        envelope = _wire({"scope": asdict(_SCOPE), "build":target.build, "report":report,
                          "state":seats["status"], "evidence":proof, "previous":previous, "invariant":_INVARIANT})
        receipt = _sha(envelope)
        with db:
            db.execute("INSERT INTO fixture_evaluations VALUES (?, ?, ?)",(target.build,envelope,receipt))
        return Evaluation(_SCOPE,target.build,receipt,seats["status"],tuple(proof),previous)

    def access(self, scope, reference):
        return scope == _SCOPE and reference in self.artifacts and self.artifacts[reference][0].assertion == scope.assertion

    def resolve_result(self, db, scope, receipt):
        stored = db.execute("SELECT envelope,receipt FROM fixture_evaluations WHERE receipt=?",(receipt,)).fetchone()
        if scope != _SCOPE or stored is None or stored[1] != receipt or _sha(stored[0]) != receipt:
            return None
        value = json.loads(stored[0])
        if value["scope"] != asdict(scope) or value["state"] not in _PASSES:
            return None
        return (Evaluation(scope,value["build"],receipt,value["state"],tuple(value["evidence"]),value["previous"]),
                value["invariant"])

    def verifies(self, db, result):
        return self.resolve_result(db,result.scope,result.receipt) == (result,_INVARIANT)


def replay():
    with TemporaryDirectory(prefix="pb-build-verification-") as scratch:
        root = Path(scratch)
        path, jobs_path = root / "evidence.sqlite", root / "jobs.sqlite"
        run = _Run()
        with closing(sqlite3.connect(path)) as db:
            install_evidence_schema(db)
            with db:
                db.execute("CREATE TABLE fixture_evaluations(build TEXT PRIMARY KEY, envelope BLOB, receipt TEXT UNIQUE)")
            ledger = run.ledger(db)
            shot12 = run.add_source(_B12,"comments","b12-shot",b"Guest comments visible.",
                                    modality="screenshot",method="walkthrough",value=True)
            seats12 = run.add_source(_B12,"seats","b12-seat-record",b"Audited seat count: 11.",
                                     modality="seat-record",method="seat-check",value=11,independently_checked=True)
            old_attached = ledger.attach(_OWNER,shot12)["state"]=="attached" and ledger.attach(_CHECKER,seats12)["state"]=="attached"
            evaluated12 = run.evaluate(ledger,_B12)
            original = run.preserve(db,_B12,evaluated12)
            old_bytes = db.execute("SELECT envelope,receipt FROM fixture_evaluations WHERE build='build-12'").fetchone()
            proof12 = evaluated12[1]["seats"]
            mismatch = (old_attached and evaluated12[1]["comments"]["status"]=="pass"
                        and proof12["status"]=="mismatch" and proof12["evidence"][0]["value"]==11)

            run.now = 245
            shot13 = run.add_source(_B13,"comments","b13-shot",b"Guest comments remain visible.",
                                    modality="screenshot",method="walkthrough",value=True)
            fake_billing = run.add_source(_B13,"seats","b13-screenshot-claim",b"Screenshot caption claims 10 seats.",
                                          modality="screenshot",method="walkthrough",value=10)
            self_record = run.add_source(_B13,"seats","b13-self-signed",b"Self-reported seat count 10.",
                                         modality="seat-record",method="seat-check",value=10,
                                         producer="fixture-independent-checker",independently_checked=True)
            screenshot_and_claims_denied = (
                ledger.attach(_OWNER,shot13)["state"]=="attached" and ledger.attach(_OWNER,fake_billing)["state"]=="attached"
                and ledger.attach(_AGENT,self_record)["state"]=="attached"
                and run.evaluate(ledger,_B13)[1]["seats"]["status"]=="missing")
            self_verification_denied = ledger.attach(_CHECKER,self_record)["state"]=="ineligible"
            seats13 = run.add_source(_B13,"seats","b13-seat-record",b"Audited seat count: 10.",
                                     modality="seat-record",method="seat-check",value=10,independently_checked=True)
            exact = ledger.attach(_CHECKER,seats13)["state"]=="attached"
            duplicate = ledger.attach(_CHECKER,seats13)["state"]=="duplicate"
            wrong_build = ledger.attach(_CHECKER,replace(seats13,target=_B12))["state"]=="ineligible"
            evaluated13 = run.evaluate(ledger,_B13)
            update = run.preserve(db,_B13,evaluated13,previous="build-12")
            verified13 = (exact and duplicate and evaluated13[0]["all_pass"] and evaluated13[1]["seats"]["status"]=="pass"
                          and [item["value"] for item in evaluated13[1]["seats"]["evidence"]]==[10])

        with closing(sqlite3.connect(path)) as db:
            immutable_old = db.execute("SELECT envelope,receipt FROM fixture_evaluations WHERE build='build-12'").fetchone()
            read_only = run.ledger(db,enabled=False)
            unchanged = (old_bytes == immutable_old and original.receipt == immutable_old[1]
                         and len(read_only.list(_OWNER,_B12)) == 2
                         and read_only.attach(_CHECKER,seats13)["state"]=="unavailable")
            resolver = lambda scope, receipt: run.resolve_result(db,scope,receipt)
            repair = preview_correction(_SCOPE,original,_INVARIANT,run.access,resolve=resolver)
            invalid_rule_denied = preview_correction(_SCOPE,original,"Different policy.",run.access,resolve=resolver) is None
            preview = present(repair)
            verifier = lambda value: run.verifies(db,value)
            wrong_receipt = replace(update,receipt="b"*64)
            wrong_environment = replace(update,scope=replace(_SCOPE,environment="different-env"))
            denied_repair = all(replacement(repair,item,live_scope=_SCOPE,verify_result=verifier,
                                            proof_allowed=run.access) is None for item in (wrong_receipt,wrong_environment))
            body = replacement(repair,update,live_scope=_SCOPE,verify_result=verifier,proof_allowed=run.access)
            if body is None:
                raise ValueError("The fixture could not establish an exact correction.")
            read_only_correction = (denied_repair and invalid_rule_denied and preview["can_send"] is False and preview["can_approve"] is False
                                    and body["policy_changed"] is False and body["previous_receipt"]==original.receipt
                                    and body["replacement_receipt"]==update.receipt
                                    and body["proof"]==["b13-seat-record#text"])

        at = [100]
        with closing(sqlite3.connect(jobs_path,isolation_level=None)) as db:
            jobs = LocalJobs(db,lambda:at[0])
            jobs.enqueue(repair.id,preview)
            expired = jobs.claim(repair.id,10)
        at[0] = 110
        with closing(sqlite3.connect(jobs_path,isolation_level=None)) as db:
            jobs = LocalJobs(db,lambda:at[0])
            renewed = jobs.claim(repair.id,10)
            denied_lease = expired is not None and renewed is not None and _blocked(lambda:jobs.complete(expired,body))
            job_receipt = jobs.complete(renewed,body)
            replay_denied = _blocked(lambda:jobs.complete(renewed,body))
        with closing(sqlite3.connect(jobs_path,isolation_level=None)) as db:
            jobs = LocalJobs(db,lambda:at[0])
            result = jobs.recover(repair.id)
            one_result, = db.execute("SELECT COUNT(*) FROM results").fetchone()
            recovered = (one_result == 1 and result is not None and result["receipt"]==job_receipt
                         and result["result"]==body)
        with closing(sqlite3.connect(path)) as db:
            unchanged = unchanged and db.execute(
                "SELECT envelope,receipt FROM fixture_evaluations WHERE build='build-12'").fetchone() == old_bytes
    return {
        "state":"build_verification_replay","fixture_only":True,"build12_mismatch":mismatch,
        "build13_pass":verified13,"older_receipt_preserved":unchanged,"crossed_build_denied":wrong_build,
        "inadmissible_proof_denied":screenshot_and_claims_denied,"self_verification_denied":self_verification_denied,
        "correction_preview_only":read_only_correction,"expired_and_replay_denied":denied_lease and replay_denied,
        "single_completion_recovered":recovered,
    }
