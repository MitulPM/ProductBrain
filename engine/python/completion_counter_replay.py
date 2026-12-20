"""Sealed PRB-064 qualification using disposable local approval/evidence facts."""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .completion_counter import CompletionCounter, Diagnostic, ProvenChange, Session, install_study_schema
    from .implementation_evidence import (
        Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, SourceFacts, Target,
        install_evidence_schema,
    )
    from .outcome_evaluation import Coverage, ExpectedAssertion, ProofRule, evaluate
else:
    from completion_counter import CompletionCounter, Diagnostic, ProvenChange, Session, install_study_schema
    from implementation_evidence import (
        Artifact, CatalogAssertion, Collector, ImplementationEvidence, Observation, SourceFacts, Target,
        install_evidence_schema,
    )
    from outcome_evaluation import Coverage, ExpectedAssertion, ProofRule, evaluate

_STUDY = "a"*32
_WORKSPACE, _PRODUCT = "fixture-workspace", "fixture-product"
_OWNER, _AGENT, _UI, _CHECKER = object(), object(), object(), object()
_START = int(datetime(2026,12,21,tzinfo=UTC).timestamp())
_WEEK = "2026-12-21"
_CLOCK = _START+120
_APPROVED = {
    "agent-change":b"Fixture approval: guest commenting, no paid seat.",
    "ui-change":b"Fixture approval: independently released contributor comments, no paid seat.",
    "partial-change":b"Fixture approval: earlier guests may comment, no paid seat.",
}


def _sha(raw):
    return sha256(raw).hexdigest()


def _wire(value):
    return json.dumps(value,sort_keys=True,separators=(",",":")).encode("utf-8")


def _product_proof(path):
    targets = {name:Target(_WORKSPACE,_PRODUCT,_sha(raw),name,"fixture-build-"+name,"offline-linux")
               for name,raw in _APPROVED.items()}
    sources, checks = {}, set()

    def authorize(db, credential, target):
        if not db.in_transaction or target not in targets.values():
            return None
        if credential is _CHECKER:
            return Collector(target,"fixture-independent-runner","machine_checked",True,True)
        if credential is _OWNER:
            return Collector(target,"fixture-owner","manual",True,True)
        return None

    def assertion(db,target,identity):
        if not db.in_transaction or target not in targets.values() or identity not in ("comments","seats"):
            return None
        return CatalogAssertion(target,identity,_START+65,
                                "seat" if identity=="seats" else "boolean",int if identity=="seats" else bool)

    def artifact_resolver(db,collector,artifact):
        if not db.in_transaction or artifact.reference not in sources:
            return None
        facts,raw = sources[artifact.reference]
        return facts if facts.target==collector.target and facts.artifact==artifact and _sha(raw)==artifact.digest else None

    proof = {}
    with closing(sqlite3.connect(path)) as db:
        install_evidence_schema(db)
        with db:
            db.execute("CREATE TABLE fixture_approved_context (change_id TEXT PRIMARY KEY, source BLOB NOT NULL)")
            db.executemany("INSERT INTO fixture_approved_context VALUES (?,?)",_APPROVED.items())
        evidence = ImplementationEvidence(db,authorize,assertion,artifact_resolver,
                 lambda current,collector,item,facts: current.in_transaction and item in checks,
                 lambda:_CLOCK,enabled=True)
        for name,target in targets.items():
            expected = []
            for identity,value,unit,method,modality in (
                ("comments",True,"boolean","interaction-check","case-transcript"),
                ("seats",11 if name=="partial-change" else 10,"seat","seat-check","seat-record"),
            ):
                ui_walkthrough = name=="ui-change" and identity=="comments"
                if ui_walkthrough:
                    method,modality = "walkthrough","screenshot"
                source_id = name+"-"+identity
                raw = _wire({"fixture":name,"check":identity,"value":value,"unit":unit})
                artifact = Artifact(source_id+"#text",_sha(raw),1,1)
                facts = SourceFacts(target,identity,artifact,source_id,"fixture-result-origin",method,modality)
                observation = Observation(target,identity,value,unit,_START+100,method,artifact)
                sources[artifact.reference] = (facts,raw)
                if not ui_walkthrough:
                    checks.add(observation)
                if evidence.attach(_OWNER if ui_walkthrough else _CHECKER,observation)["state"]!="attached":
                    raise ValueError("Disposable evidence could not be attached.")
                expected_value = 10 if identity=="seats" else True
                expected.append(ExpectedAssertion(target,identity,expected_value,unit,
                    "billing" if identity=="seats" else "interaction",60,
                    (ProofRule("manual" if ui_walkthrough else "machine_checked",method,modality),)))
            snapshot = evidence.read_snapshot(_OWNER,target)
            result = evaluate(target,tuple(expected),snapshot.records,Coverage.from_snapshot(snapshot),
                              built_at=_START+65,now=_CLOCK,authorized=snapshot.records.__contains__)
            approved, = db.execute("SELECT source FROM fixture_approved_context WHERE change_id=?",(name,)).fetchone()
            approval_digest = _sha(approved)
            last_proof_at = max(item["recorded_at"] for check in result["checks"] for item in check["evidence"])
            proof[name] = ProvenChange(_WORKSPACE,_PRODUCT,name,approval_digest,_sha(_wire(result)),
                _START+15,_START+60,last_proof_at,"agent" if name=="agent-change" else "ui","trial",
                approval_digest==target.decision_hash,all(row.target==target for row in snapshot.records),
                all(check["status"]=="pass" for check in result["checks"] if check["id"]=="seats"),
                result["coverage_complete"],("comments","seats"),
                tuple((check["id"],check["status"]) for check in result["checks"]),"measured")
    return proof


def replay():
    with TemporaryDirectory(prefix="pb-completion-counter-") as scratch:
        root = Path(scratch)
        product_path, study_path = root/"product-fixture.sqlite", root/"study-fixture.sqlite"
        proof = _product_proof(product_path)
        product_bytes = product_path.read_bytes()
        clock = [_START]

        def access(current, credential, study):
            if not current.in_transaction or study!=_STUDY or credential not in (_OWNER,_AGENT,_UI):
                return None
            return Session(study,_WORKSPACE,True,credential is _OWNER)

        def resolve(current, session, purpose, handle):
            if not current.in_transaction or session.workspace!=_WORKSPACE:
                return None
            if purpose=="attempt" and handle=="partial-attempt":
                return Diagnostic(_WORKSPACE,"fixture-partial-attempt","attempt",_START+80,"ui","trial","partial")
            if purpose!="completion":
                return None
            if handle=="internal":
                return replace(proof["ui-change"],origin="internal",change="internal-demo")
            if handle=="retry-agent":
                return proof["agent-change"]
            return proof.get(handle)

        with closing(sqlite3.connect(study_path)) as db:
            install_study_schema(db)
            default = CompletionCounter(db,access,resolve,lambda:clock[0])
            default_off = (default.opt_in(_OWNER,_STUDY,zone="UTC") == {"state":"unavailable"}
                           and default.record(_AGENT,_STUDY,"completion","agent-change")=={"state":"not_recording"}
                           and default.weekly(_OWNER,_STUDY,_WEEK)=={"state":"unavailable"})
            live = CompletionCounter(db,access,resolve,lambda:clock[0],enabled=True)
            consent = live.opt_in(_OWNER,_STUDY,zone="UTC")["state"]=="opted_in"
            clock[0]=_CLOCK
            agent_once = live.record(_AGENT,_STUDY,"completion","agent-change")["state"]=="recorded"
            ui_once = live.record(_UI,_STUDY,"completion","ui-change")["state"]=="recorded"
            repeat = live.record(_UI,_STUDY,"completion","retry-agent")["state"]=="duplicate"
            partial = live.record(_UI,_STUDY,"completion","partial-change")["state"]=="not_qualified"
            missing = live.record(_UI,_STUDY,"completion","no-exact-proof")["state"]=="not_qualified"
            internal = live.record(_UI,_STUDY,"completion","internal")["state"]=="not_qualified"
            diagnostic = live.record(_UI,_STUDY,"attempt","partial-attempt")["state"]=="recorded"
            aggregate = live.weekly(_OWNER,_STUDY,_WEEK)
            separate = (diagnostic and aggregate["as_reported"]==2 and aggregate["corrected"]==2
                        and aggregate["diagnostics"]["attempt"]["partial"]==1)
            opted_out = (live.opt_out(_OWNER,_STUDY)["state"]=="opted_out"
                         and live.record(_AGENT,_STUDY,"completion","agent-change")["state"]=="not_recording")
        with closing(sqlite3.connect(study_path)) as db:
            live = CompletionCounter(db,access,resolve,lambda:clock[0],enabled=True)
            persisted = live.weekly(_OWNER,_STUDY,_WEEK)["as_reported"]==2
            purged = live.purge(_OWNER,_STUDY)["state"]=="purged"
            erased = all(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()==(0,) for table in (
                "completion_studies_v1","completion_events_v1","completion_changes_v1","completion_restatements_v1",
            ))
            purged = purged and erased and live.weekly(_OWNER,_STUDY,_WEEK)=={"state":"unavailable"}
        untouched = product_path.read_bytes()==product_bytes
    return {
        "state":"completion_counter_replay","fixture_only":True,"default_off":default_off,"explicit_consent":consent,
        "agent_and_ui_once":agent_once and ui_once and persisted,"repeat_excluded":repeat,
        "missing_partial_internal_excluded":missing and partial and internal,"diagnostics_separate":separate,
        "opt_out_stops":opted_out,"study_rows_purged":purged,"product_bytes_preserved":untouched,
    }
