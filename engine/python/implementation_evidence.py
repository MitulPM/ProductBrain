"""Local implementation observations, independent of approval or outcome evaluation."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
import sqlite3

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z")
_REF = re.compile(r"[A-Za-z0-9:_-]{1,128}#(?:text|artifact)\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_KINDS = ("manual", "agent_reported", "machine_checked")
_MAX_RECORDS = 128


def _key(value):
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _sha(value):
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _timestamp(value):
    return type(value) is int and 0 <= value < 2**53


def _value(value):
    return (type(value) is bool or type(value) is int and abs(value) < 2**53
            or isinstance(value, str) and 1 <= len(value) <= 512 and bool(value.strip()) and "\x00" not in value)


def _wire(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return sha256(_wire(value).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Target:
    workspace: str
    product: str
    decision_hash: str
    case: str
    build: str
    environment: str

    def __post_init__(self):
        if not _sha(self.decision_hash) or not all(map(_key,
                (self.workspace,self.product,self.case,self.build,self.environment))):
            raise ValueError("An exact scoped build target is required.")


@dataclass(frozen=True)
class Artifact:
    reference: str
    digest: str
    first: int | None = None
    last: int | None = None

    def __post_init__(self):
        if not isinstance(self.reference,str) or not _REF.fullmatch(self.reference) or not _sha(self.digest):
            raise ValueError("An immutable source version is required.")
        if self.reference.endswith("#text"):
            if type(self.first) is not int or type(self.last) is not int or not 1 <= self.first <= self.last <= 20000:
                raise ValueError("An exact line range is required.")
        elif self.first is not None or self.last is not None:
            raise ValueError("Binary artifacts use an exact whole-file version.")


@dataclass(frozen=True)
class Observation:
    target: Target
    assertion: str
    value: bool | int | str
    unit: str
    observed_at: int
    method: str
    source: Artifact

    def __post_init__(self):
        if (not isinstance(self.target,Target) or not _key(self.assertion) or not _value(self.value)
                or not _key(self.unit) or not _timestamp(self.observed_at) or not _key(self.method)
                or not isinstance(self.source,Artifact)):
            raise ValueError("A bounded observed value and exact source are required.")


@dataclass(frozen=True)
class CatalogAssertion:
    """Authoritative attention target and measurement shape; not a claim that it passed."""
    target: Target
    assertion: str
    built_at: int
    unit: str
    value_type: type

    def __post_init__(self):
        if (not isinstance(self.target,Target) or not _key(self.assertion) or not _timestamp(self.built_at)
                or not _key(self.unit) or self.value_type not in (bool,int,str)):
            raise ValueError("An exact build and measurement schema are required.")


@dataclass(frozen=True)
class SourceFacts:
    """Rehydrated by a trusted resolver from the exact, currently readable artifact."""
    target: Target
    assertion: str
    artifact: Artifact
    origin: str
    producer: str
    method: str
    modality: str

    def __post_init__(self):
        if (not isinstance(self.target,Target) or not isinstance(self.artifact,Artifact) or
                not all(map(_key,(self.assertion,self.origin,self.producer,self.method,self.modality)))):
            raise ValueError("Trusted source facts must preserve attribution.")


@dataclass(frozen=True)
class Collector:
    """Derived by the owner adapter, never deserialized from submitted observations."""
    target: Target
    principal: str
    kind: str
    read_allowed: bool
    attach_allowed: bool

    def __post_init__(self):
        if (not isinstance(self.target,Target) or not _key(self.principal) or self.kind not in _KINDS
                or type(self.read_allowed) is not bool or type(self.attach_allowed) is not bool
                or (self.attach_allowed and not self.read_allowed)):
            raise ValueError("A scoped intake capability is required.")


@dataclass(frozen=True)
class ObservationRecord:
    target: Target
    assertion: str
    value: bool | int | str
    unit: str
    observed_at: int
    recorded_at: int
    method: str
    source: Artifact
    kind: str
    collector: str
    modality: str
    origin: str
    producer: str | None = None


@dataclass(frozen=True)
class ObservationSnapshot:
    """Authorized visible rows and an explicit coverage claim, without hidden counts."""

    target: Target
    available: bool
    complete: bool
    records: tuple[ObservationRecord, ...]

    def __post_init__(self):
        if (not isinstance(self.target,Target) or type(self.available) is not bool or type(self.complete) is not bool
                or (self.complete and not self.available) or (not self.available and self.records)
                or not isinstance(self.records,tuple) or len(self.records) > _MAX_RECORDS
                or not all(isinstance(row,ObservationRecord) and row.target == self.target for row in self.records)):
            raise ValueError("An exact observation snapshot is required.")


def install_evidence_schema(db):
    """Explicit additive fixture/development schema. No automatic migration or live intake."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS implementation_observations_v1 (
            target TEXT NOT NULL, assertion TEXT NOT NULL, origin TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE,
            record TEXT NOT NULL, PRIMARY KEY(target,assertion,origin))""")


class ImplementationEvidence:
    """Only trusted runtime adapters may resolve credentials, exact bytes and machine proof.

    authorize(db, credential, target) -> Collector or None.
    assertion(db, target, assertion_id) -> CatalogAssertion or None.
    source(db, collector, artifact) -> SourceFacts or None; must verify exact readable bytes.
    machine_proof(db, collector, observation, source_facts) -> True only from independent
    attested structured results; it must not evaluate or execute submitted artifact bytes.
    Source facts and authority are read using the same transaction as intake. No method
    writes policy, grants authority, or marks an assertion verified.
    """

    def __init__(self, db, authorize, assertion, source, machine_proof, clock, *, enabled=False):
        if not all(map(callable,(authorize,assertion,source,machine_proof,clock))) or type(enabled) is not bool:
            raise ValueError("An explicit owner-side evidence boundary is required.")
        self.db, self._authorize, self._assertion, self._source = db, authorize, assertion, source
        self._machine_proof, self._clock, self.enabled = machine_proof, clock, enabled

    def _collector(self, credential, target):
        if not isinstance(target,Target):
            return None
        collector = self._authorize(self.db,credential,target)
        return collector if isinstance(collector,Collector) and collector.target == target and collector.read_allowed else None

    def _live_source(self, collector, observation):
        metadata = self._source(self.db,collector,observation.source)
        if (not isinstance(metadata,SourceFacts) or metadata.target != observation.target
                or metadata.artifact != observation.source or metadata.method != observation.method
                or metadata.assertion != observation.assertion):
            return None
        return metadata

    @staticmethod
    def _read_record(raw, receipt):
        payload = json.loads(raw)
        if _digest(payload) != receipt:
            return None
        payload["target"] = Target(**payload["target"])
        payload["source"] = Artifact(**payload["source"])
        record = ObservationRecord(**payload)
        if not _timestamp(record.recorded_at) or record.kind not in _KINDS or not all(
                map(_key,(record.collector,record.modality,record.origin,record.producer))):
            return None
        Observation(record.target,record.assertion,record.value,record.unit,record.observed_at,record.method,record.source)
        return record

    def attach(self, credential, observation):
        if not self.enabled or not isinstance(observation,Observation):
            return {"state":"unavailable"}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            collector = self._collector(credential,observation.target)
            if collector is None or not collector.attach_allowed:
                return {"state":"unavailable"}
            assertion = self._assertion(self.db,observation.target,observation.assertion)
            recorded = self._clock()
            if (not isinstance(assertion,CatalogAssertion) or assertion.target != observation.target
                    or assertion.assertion != observation.assertion or assertion.unit != observation.unit
                    or type(observation.value) is not assertion.value_type or not _timestamp(recorded)
                    or not assertion.built_at <= observation.observed_at <= recorded):
                return {"state":"ineligible"}
            facts = self._live_source(collector,observation)
            if facts is None:
                return {"state":"ineligible"}
            if collector.kind == "machine_checked" and (collector.principal == facts.producer or
                    self._machine_proof(self.db,collector,observation,facts) is not True):
                return {"state":"ineligible"}
            target_hash = _digest(asdict(observation.target))
            previous = self.db.execute("""SELECT receipt,record FROM implementation_observations_v1
                WHERE target=? AND assertion=? AND origin=?""",(target_hash,observation.assertion,facts.origin)).fetchone()
            if previous is not None:
                receipt, raw = previous
                try:
                    existing = self._read_record(raw,receipt)
                except (ValueError,TypeError,KeyError):
                    return {"state":"unavailable"}
                if existing is None or existing.target != observation.target or existing.assertion != observation.assertion:
                    return {"state":"unavailable"}
                if (existing.source.digest,existing.source.first,existing.source.last,existing.value,existing.unit,
                    existing.observed_at,existing.method,existing.modality,existing.producer) != (
                    observation.source.digest,observation.source.first,observation.source.last,observation.value,
                    observation.unit,observation.observed_at,observation.method,facts.modality,facts.producer):
                    return {"state":"origin_conflict"}   # The first record is never rewritten.
                return {"state":"duplicate"}
            count, = self.db.execute("""SELECT COUNT(*) FROM implementation_observations_v1 WHERE target=?""",
                                     (target_hash,)).fetchone()
            if count >= _MAX_RECORDS:
                return {"state":"limit"}
            record = ObservationRecord(observation.target,observation.assertion,observation.value,observation.unit,
                                       observation.observed_at,recorded,observation.method,observation.source,
                                       collector.kind,collector.principal,facts.modality,facts.origin,facts.producer)
            payload = asdict(record)
            receipt = _digest(payload)
            self.db.execute("INSERT INTO implementation_observations_v1 VALUES (?,?,?,?,?)",
                            (target_hash,observation.assertion,facts.origin,receipt,_wire(payload)))
        return {"state":"attached","id":receipt}

    def list(self, credential, target):
        """Compatibility read only. Use read_snapshot, not list, to attest coverage."""
        return self.read_snapshot(credential,target).records if isinstance(target,Target) else ()

    def read_snapshot(self, credential, target):
        """Withheld or corrupt in-scope rows make coverage incomplete, never complete."""
        if not isinstance(target,Target):
            raise ValueError("An exact target is required.")
        unavailable = ObservationSnapshot(target,False,False,())
        try:
            with self.db:
                self.db.execute("BEGIN")
                collector = self._collector(credential,target)
                if collector is None:
                    return unavailable
                rows = self.db.execute("""SELECT receipt,record,assertion,origin FROM implementation_observations_v1
                    WHERE target=? ORDER BY rowid LIMIT ?""",(_digest(asdict(target)),_MAX_RECORDS+1)).fetchall()
                if len(rows) > _MAX_RECORDS:
                    return ObservationSnapshot(target,True,False,())
                visible, complete = [], True
                for receipt,raw,assertion,origin in rows:
                    try:
                        record = self._read_record(raw,receipt)
                        if record is None or (record.target,record.assertion,record.origin) != (target,assertion,origin):
                            complete = False
                            continue
                        observed = Observation(record.target,record.assertion,record.value,record.unit,
                                               record.observed_at,record.method,record.source)
                        facts = self._live_source(collector,observed)
                    except (ValueError,TypeError,KeyError,OSError):
                        complete = False
                        continue
                    if facts is not None and (facts.origin,facts.modality,facts.producer) == (
                            record.origin,record.modality,record.producer):
                        visible.append(record)
                    else:
                        complete = False
                return ObservationSnapshot(target,True,complete,tuple(visible))
        except (OSError,sqlite3.Error):
            return unavailable
