"""Opt-in local study counter. No telemetry transport or product-record writer."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import hmac
import json
import re
from secrets import token_bytes
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_STUDY = re.compile(r"[0-9a-f]{32}\Z")
_PURPOSES = ("exposure","attempt","coverage","return")
_STATES = ("pass","mismatch","missing","stale","conflicting")
_SURFACES = ("agent","ui")
_ORIGINS = ("trial","internal","demo")
_DAY = 86400

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS completion_studies_v1 (
        study TEXT PRIMARY KEY, workspace_token TEXT NOT NULL, salt BLOB NOT NULL,
        zone TEXT NOT NULL, start INTEGER NOT NULL, expires INTEGER NOT NULL, active INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS completion_events_v1 (
        study TEXT NOT NULL, event TEXT NOT NULL, purpose TEXT NOT NULL, week TEXT NOT NULL,
        relative_day INTEGER NOT NULL, surface TEXT NOT NULL, quality TEXT NOT NULL,
        PRIMARY KEY(study,event,purpose))""",
    """CREATE TABLE IF NOT EXISTS completion_changes_v1 (
        study TEXT NOT NULL, change_token TEXT NOT NULL, approval_token TEXT NOT NULL, proof_token TEXT NOT NULL,
        week TEXT NOT NULL, relative_day INTEGER NOT NULL, surface TEXT NOT NULL,
        PRIMARY KEY(study,change_token), UNIQUE(study,proof_token))""",
    """CREATE TABLE IF NOT EXISTS completion_restatements_v1 (
        study TEXT NOT NULL, change_token TEXT NOT NULL, correction_token TEXT NOT NULL, reason TEXT NOT NULL,
        PRIMARY KEY(study,change_token,correction_token))""",
)


def install_study_schema(db):
    """Explicit additive boundary; studies remain off and no ordinary DB is migrated."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        for statement in _SCHEMA:
            db.execute(statement)


def _matches(pattern, value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def _key(value):
    return _matches(_KEY,value)


def _epoch(value):
    return type(value) is int and 0 <= value <= 9_000_000_000


def _ids(values):
    return (isinstance(values,tuple) and 1 <= len(values) <= 48
            and all(map(_key,values)) and len(set(values)) == len(values))


def _token(secret, *parts):
    data = json.dumps(parts, ensure_ascii=True, separators=(",",":")).encode("ascii")
    return hmac.new(secret,data,sha256).hexdigest()


def _zone(zone):
    if not isinstance(zone,str) or not re.fullmatch(r"[A-Za-z][A-Za-z_+0-9/-]{0,63}",zone):
        raise ValueError("Choose UTC or a named time zone.")
    try:
        return ZoneInfo(zone)
    except (ZoneInfoNotFoundError,ValueError) as error:
        raise ValueError("Choose UTC or a named time zone.") from error


def _local_date(timestamp, zone):
    return datetime.fromtimestamp(timestamp,UTC).astimezone(_zone(zone)).date()


def _period(timestamp, zone):
    local = _local_date(timestamp,zone)
    return (local-timedelta(days=local.weekday())).isoformat()


def _monday(value):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError,ValueError):
        return False
    return parsed.isoformat() == value and parsed.weekday() == 0


@dataclass(frozen=True)
class Session:
    """The trusted resolver establishes workspace and current measuring permissions."""

    study: str
    workspace: str
    may_record: bool
    steward: bool

    def __post_init__(self):
        if (not _matches(_STUDY,self.study) or not _key(self.workspace)
                or type(self.may_record) is not bool or type(self.steward) is not bool):
            raise ValueError("An exact authorized study session is required.")


@dataclass(frozen=True)
class Diagnostic:
    workspace: str
    id: str
    purpose: str
    at: int
    surface: str
    origin: str
    quality: str
    prior_session_at: int | None = None
    independent_return: bool = False

    def __post_init__(self):
        if (not _key(self.workspace) or not _key(self.id) or self.purpose not in _PURPOSES or not _epoch(self.at)
                or self.surface not in _SURFACES or self.origin not in _ORIGINS
                or self.quality not in ("complete","partial","unverified")
                or (self.prior_session_at is not None and not _epoch(self.prior_session_at))
                or type(self.independent_return) is not bool
                or (self.purpose!="return" and (self.prior_session_at is not None or self.independent_return))):
            raise ValueError("A typed study diagnostic is required.")


@dataclass(frozen=True)
class ProvenChange:
    """Exact, previously verified facts rehydrated from the owner-side product adapter."""

    workspace: str
    product: str
    change: str
    approval_digest: str
    proof_digest: str
    retrieved_at: int
    executed_at: int
    last_proof_at: int
    surface: str
    origin: str
    approved: bool
    exact_target: bool
    safeguards_preserved: bool
    complete_coverage: bool
    required: tuple[str, ...]
    outcomes: tuple[tuple[str, str], ...]
    measurement: str

    def __post_init__(self):
        if (not all(map(_key,(self.workspace,self.product,self.change)))
                or not all(_matches(_HASH,v) for v in (self.approval_digest,self.proof_digest))
                or not all(map(_epoch,(self.retrieved_at,self.executed_at,self.last_proof_at)))
                or self.surface not in _SURFACES or self.origin not in _ORIGINS
                or not all(type(v) is bool for v in (self.approved,self.exact_target,
                                                   self.safeguards_preserved,self.complete_coverage))
                or not _ids(self.required) or not isinstance(self.outcomes,tuple) or len(self.outcomes) > 48
                or any(not isinstance(row,tuple) or len(row)!=2 or not _key(row[0]) or row[1] not in _STATES
                       for row in self.outcomes)
                or len({name for name,_ in self.outcomes}) != len(self.outcomes)
                or self.measurement not in ("measured","pending_not_required","pending_required")):
            raise ValueError("An exact approved-context and proof attestation is required.")

    @property
    def qualifies(self):
        results = dict(self.outcomes)
        return (self.origin=="trial" and self.approved and self.exact_target and self.safeguards_preserved
                and self.complete_coverage and self.retrieved_at < self.executed_at <= self.last_proof_at
                and self.measurement != "pending_required" and set(results) == set(self.required)
                and all(results[item]=="pass" for item in self.required))


@dataclass(frozen=True)
class Restatement:
    workspace: str
    product: str
    change: str
    original_proof: str
    correction: str
    reason: str

    def __post_init__(self):
        if (not all(map(_key,(self.workspace,self.product,self.change)))
                or not all(_matches(_HASH,v) for v in (self.original_proof,self.correction))
                or self.reason not in ("mismatch","stale","conflicting","revoked")):
            raise ValueError("An exact trusted withdrawn qualification is required.")


class CompletionCounter:
    """Mutations touch study tables only; adapters resolve facts, not submitted payload booleans.

    access(db, credential, study) -> Session or None from present scope and consent permissions.
    resolve(db, session, purpose, handle) -> Diagnostic, ProvenChange, or Restatement
    from the authoritative context/proof ledger; handles are not inferred from client records.
    """

    def __init__(self, db, access, resolve, clock, *, enabled=False):
        if not all(map(callable,(access,resolve,clock))) or type(enabled) is not bool:
            raise ValueError("A trusted opt-in study adapter is required.")
        self.db,self._access,self._resolve,self._clock,self.enabled = db,access,resolve,clock,enabled

    def _session(self, credential, study):
        if not _matches(_STUDY,study):
            return None
        current = self._access(self.db,credential,study)
        return current if isinstance(current,Session) and current.study==study else None

    def _stored(self, session):
        raw = self.db.execute("""SELECT workspace_token,salt,zone,start,expires,active
            FROM completion_studies_v1 WHERE study=?""",(session.study,)).fetchone()
        return raw if raw is not None and raw[0]==_token(raw[1],"workspace",session.workspace) else None

    def opt_in(self, credential, study, *, zone, retention_days=30):
        if not self.enabled or type(retention_days) is not int or not 1<=retention_days<=30:
            return {"state":"unavailable"}
        basis = _zone(zone)
        now = self._clock()
        if not _epoch(now):
            return {"state":"unavailable"}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            session = self._session(credential,study)
            if session is None or not session.steward:
                return {"state":"unavailable"}
            if self.db.execute("SELECT 1 FROM completion_studies_v1 WHERE study=?",(study,)).fetchone():
                return {"state":"study_exists"} if self._stored(session) is not None else {"state":"unavailable"}
            salt = token_bytes(32)
            self.db.execute("INSERT INTO completion_studies_v1 VALUES (?,?,?,?,?,?,1)",
                            (study,_token(salt,"workspace",session.workspace),salt,basis.key,now,now+retention_days*_DAY))
        return {"state":"opted_in","time_basis":basis.key}

    def _recording(self, credential, study, now):
        if not self.enabled or not _epoch(now):
            return None,None
        session = self._session(credential,study)
        if session is None or not session.may_record:
            return None,None
        row = self._stored(session)
        if row is None or not row[5] or not row[3]<=now<row[4]:
            return None,None
        return session,row

    def record(self, credential, study, purpose, handle):
        if not _key(handle) or purpose not in (*_PURPOSES,"completion","restatement"):
            return {"state":"unavailable"}
        now = self._clock()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            session,row = self._recording(credential,study,now)
            if session is None:
                return {"state":"not_recording"}
            _,salt,zone,start,_,_ = row
            fact = self._resolve(self.db,session,purpose,handle)
            if purpose in _PURPOSES:
                if (not isinstance(fact,Diagnostic) or fact.workspace!=session.workspace or fact.origin!="trial"
                        or fact.purpose!=purpose or not start<=fact.at<=now
                        or (purpose=="return" and not (
                            fact.quality=="complete" and fact.independent_return and fact.prior_session_at is not None
                            and start<=fact.prior_session_at<fact.at<=fact.prior_session_at+28*_DAY
                            and _local_date(fact.at,zone)>_local_date(fact.prior_session_at,zone)))):
                    return {"state":"not_qualified"}
                inserted = self.db.execute("""INSERT INTO completion_events_v1 VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(study,event,purpose) DO NOTHING""",
                    (study,_token(salt,"event",fact.id),fact.purpose,_period(fact.at,zone),
                     (fact.at-start)//_DAY,fact.surface,fact.quality)).rowcount
            elif purpose=="completion":
                if (not isinstance(fact,ProvenChange) or fact.workspace!=session.workspace or not fact.qualifies
                        or not start<=fact.retrieved_at<=fact.last_proof_at<=now):
                    return {"state":"not_qualified"}
                inserted = self.db.execute("""INSERT INTO completion_changes_v1 VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT DO NOTHING""",
                    (study,_token(salt,"change",fact.product,fact.change),_token(salt,"approval",fact.approval_digest),
                     _token(salt,"proof",fact.proof_digest),_period(fact.last_proof_at,zone),
                     (fact.last_proof_at-start)//_DAY,fact.surface)).rowcount
            else:
                if not isinstance(fact,Restatement) or fact.workspace!=session.workspace:
                    return {"state":"not_qualified"}
                change = _token(salt,"change",fact.product,fact.change)
                current = self.db.execute("""SELECT proof_token FROM completion_changes_v1
                   WHERE study=? AND change_token=?""",(study,change)).fetchone()
                if current != (_token(salt,"proof",fact.original_proof),):
                    return {"state":"not_qualified"}
                inserted = self.db.execute("""INSERT INTO completion_restatements_v1 VALUES (?,?,?,?)
                    ON CONFLICT(study,change_token,correction_token) DO NOTHING""",
                    (study,change,_token(salt,"correction",fact.correction),fact.reason)).rowcount
        return {"state":"recorded" if inserted else "duplicate"}

    def weekly(self, credential, study, week):
        """Local aggregate only. Non-consent is unavailable, never a zero count."""
        if not _monday(week):
            return {"state":"unavailable"}
        with self.db:
            self.db.execute("BEGIN")
            session = self._session(credential,study)
            row = self._stored(session) if session and session.steward else None
            now = self._clock()
            if row is None or not _epoch(now) or now>=row[4] or week<_period(row[3],row[2]) or week>_period(now,row[2]):
                return {"state":"unavailable"}
            grouped = {purpose:{"complete":0,"partial":0,"unverified":0} for purpose in _PURPOSES}
            rows = self.db.execute("""SELECT purpose,quality,COUNT(*) FROM completion_events_v1
                WHERE study=? AND week=? GROUP BY purpose,quality""",(study,week))
            for purpose,quality,count in rows:
                grouped[purpose][quality] = count
            reported, corrected = self.db.execute("""SELECT COUNT(*), SUM(CASE WHEN EXISTS(
                SELECT 1 FROM completion_restatements_v1 r WHERE r.study=c.study AND r.change_token=c.change_token
                ) THEN 0 ELSE 1 END) FROM completion_changes_v1 c WHERE study=? AND week=?""",(study,week)).fetchone()
            return {"state":"local_week", "time_basis":row[2], "week":week,
                    "counting_active":bool(row[5] and self.enabled), "as_reported":reported,
                    "corrected":corrected or 0,"restated_changes":reported-(corrected or 0),"diagnostics":grouped}

    def opt_out(self, credential, study):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            session = self._session(credential,study)
            row = self._stored(session) if session and session.steward else None
            if row is None:
                return {"state":"unavailable"}
            self.db.execute("UPDATE completion_studies_v1 SET active=0 WHERE study=?",(study,))
        return {"state":"opted_out"}

    def expire(self, credential, study):
        """Local retention hook. Call from a trusted owner-side study maintenance step."""
        return self._purge(credential,study,expired_only=True)

    def purge(self, credential, study):
        """Explicit study deletion; no product table is reachable."""
        return self._purge(credential,study,expired_only=False)

    def _purge(self, credential, study, *, expired_only):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            session = self._session(credential,study)
            row = self._stored(session) if session and session.steward else None
            if row is None:
                return {"state":"unavailable"}
            now = self._clock()
            if expired_only and (not _epoch(now) or now<row[4]):
                return {"state":"not_expired"}
            self.db.execute("DELETE FROM completion_restatements_v1 WHERE study=?",(study,))
            self.db.execute("DELETE FROM completion_events_v1 WHERE study=?",(study,))
            self.db.execute("DELETE FROM completion_changes_v1 WHERE study=?",(study,))
            self.db.execute("DELETE FROM completion_studies_v1 WHERE study=?",(study,))
        return {"state":"purged"}
