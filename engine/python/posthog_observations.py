"""Offline PostHog-shaped aggregate intake. No credentials, API calls, raw events or policy."""

from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ID = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_FILTER_NAMES = frozenset(("plan","region","surface","event_group","enrollment"))
_FIELDS = frozenset(("identity","start","end","complete","suppressed","revision",
                     "published_at","numerator","denominator"))
_MAX_COUNT = 10**9
_UNKNOWN = {"state":"unavailable"}
_LIMIT = 128


def _id(value):
    return isinstance(value,str) and _ID.fullmatch(value) is not None


def _number(value, minimum=0, maximum=2**53-1):
    return type(value) is int and minimum<=value<=maximum


def _wire(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))


def _digest(value):
    return sha256(_wire(value).encode("ascii")).hexdigest()


def _zone(name):
    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z][A-Za-z_+0-9/-]{0,63}",name):
        raise ValueError("A declared local report time zone is required.")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError,ValueError) as error:
        raise ValueError("A declared local report time zone is required.") from error


def _date(value):
    if not isinstance(value,str) or len(value)!=10:
        raise ValueError("An exact reporting boundary is required.")
    parsed = date.fromisoformat(value)
    if parsed.isoformat()!=value or not 1970<=parsed.year<2240:
        raise ValueError("An exact reporting boundary is required.")
    return parsed


@dataclass(frozen=True, repr=False)
class Query:
    workspace: str
    product: str
    account: int
    project: int
    query_id: str
    revision: str
    metric: str
    definition_revision: str
    definition_hash: str
    cohort: str
    population_revision: str
    filters: tuple[tuple[str,str], ...]
    zone: str
    cadence: str
    minimum_denominator: int

    def __post_init__(self):
        if (not all(map(_id,(self.workspace,self.product,self.query_id,self.revision,self.metric,
                            self.definition_revision,self.cohort,self.population_revision)))
                or not _number(self.account,1) or not _number(self.project,1)
                or not isinstance(self.definition_hash,str) or not _DIGEST.fullmatch(self.definition_hash)
                or not isinstance(self.filters,tuple) or len(self.filters)>len(_FILTER_NAMES)
                or any(not isinstance(row,tuple) or len(row)!=2 or not isinstance(row[0],str)
                       or row[0] not in _FILTER_NAMES or not _id(row[1]) for row in self.filters)
                or len({name for name,_ in self.filters})!=len(self.filters)
                or self.cadence not in ("weekly","monthly") or not _number(self.minimum_denominator,2,_MAX_COUNT)):
            raise ValueError("An approved bounded aggregate definition is required.")
        _zone(self.zone)

    def identity(self):
        """Fixed provider-shaped selector; local scope and raw filter text never leave the host."""
        return {"account":self.account,"project":self.project,"query":self.query_id,"query_revision":self.revision,
                "metric":self.metric,"definition_revision":self.definition_revision,"definition_hash":self.definition_hash,
                "cohort":self.cohort,"population_revision":self.population_revision,
                "filters_digest":_digest(sorted(self.filters)),"zone":self.zone,"cadence":self.cadence,"unit":"percent"}

    @property
    def fingerprint(self):
        return _digest({"workspace":self.workspace,"product":self.product,"selector":self.identity(),
                        "minimum_denominator":self.minimum_denominator})


@dataclass(frozen=True, repr=False)
class Permit:
    query: Query
    grant: str
    generation: str
    expires_at: int
    refresh: bool
    retain: bool

    def __post_init__(self):
        if (not isinstance(self.query,Query) or not all(map(_id,(self.grant,self.generation)))
                or not _number(self.expires_at,1) or type(self.refresh) is not bool or type(self.retain) is not bool):
            raise ValueError("An exact owner-approved aggregate permit is required.")


@dataclass(frozen=True, repr=False)
class Aggregate:
    query: str
    start: str
    end: str
    revision: str
    published_at: int
    retrieved_at: int
    status: str
    numerator: int | None
    denominator: int | None
    # Owner grant lineage and offline classification are explicit.
    grant: str
    generation: str

    def __post_init__(self):
        statuses = ("observed","suppressed","partial_period","missing_denominator",
                    "insufficient_denominator","missing_observation")
        if (not isinstance(self.query,str) or not _DIGEST.fullmatch(self.query)
                or not all(map(_id,(self.revision,self.grant,self.generation)))
                or _date(self.start)>=_date(self.end)
                or not all(map(_number,(self.published_at,self.retrieved_at)))
                or self.published_at>self.retrieved_at or self.status not in statuses
                or self.status=="observed" and (not _number(self.numerator,0,_MAX_COUNT)
                    or not _number(self.denominator,2,_MAX_COUNT) or self.numerator>self.denominator)
                or self.status!="observed" and (self.numerator is not None or self.denominator is not None)):
            raise ValueError("An exact normalized aggregate is required.")

    @property
    def id(self):
        return _digest({"query":self.query,"start":self.start,"end":self.end,"revision":self.revision})


def _period(query, start, end):
    a,b = _date(start),_date(end)
    if query.cadence=="weekly":
        aligned = a.weekday()==0 and b-a==timedelta(days=7)
    else:
        following = date(a.year+(a.month==12),a.month%12+1,1)
        aligned = a.day==1 and b==following
    if not aligned:
        raise ValueError("The observation does not use an approved reporting period.")
    return int(datetime.combine(b,time.min,_zone(query.zone)).astimezone(UTC).timestamp())


def _normalize(query, permit, payload, retrieved_at):
    if (type(payload) is not dict or set(payload)!=_FIELDS or type(payload["identity"]) is not dict
            or not _id(payload["revision"]) or type(payload["complete"]) is not bool
            or type(payload["suppressed"]) is not bool or not _number(payload["published_at"])
            or payload["published_at"]>retrieved_at):
        raise ValueError("Unsupported aggregate response.")
    exact = query.identity()
    supplied = payload["identity"]
    if set(supplied)!=set(exact) or any(type(supplied[key]) is not type(value) or supplied[key]!=value
                                      for key,value in exact.items()):
        raise ValueError("The aggregate report does not match the approved identity.")
    end = _period(query,payload["start"],payload["end"])
    n,d = payload["numerator"],payload["denominator"]
    if any(value is not None and not _number(value,0,_MAX_COUNT) for value in (n,d)):
        raise ValueError("The aggregate values are not supported.")
    if payload["suppressed"]:
        status = "suppressed"
    elif not payload["complete"] or payload["published_at"]<end:
        status = "partial_period"
    elif d is None or d==0:
        status = "missing_denominator"
    elif d<query.minimum_denominator:
        status = "insufficient_denominator"
    elif n is None:
        status = "missing_observation"
    elif n>d:
        raise ValueError("The aggregate values are not supported.")
    else:
        status = "observed"
    return Aggregate(query.fingerprint,payload["start"],payload["end"],payload["revision"],
                     payload["published_at"],retrieved_at,status,n if status=="observed" else None,
                     d if status=="observed" else None,permit.grant,permit.generation)


def _rate(row):
    if (row.status!="observed" or not _number(row.numerator,0,_MAX_COUNT)
            or not _number(row.denominator,1,_MAX_COUNT) or row.numerator>row.denominator):
        return None
    return Fraction(100*row.numerator,row.denominator)


def compare(before, after):
    """Fixed view over authorized dated aggregate records. Never infer causation."""
    if not isinstance(before,Aggregate) or not isinstance(after,Aggregate):
        return {"state":"incomparable","reason":"observation_unavailable","delta":None}
    if before.query != after.query:
        return {"state":"incomparable","reason":"definition_or_scope_changed","delta":None}
    if before.end!=after.start or before.start>=before.end or after.start>=after.end:
        return {"state":"incomparable","reason":"reporting_periods_not_adjacent","delta":None}
    a,b = _rate(before),_rate(after)
    if a is None or b is None:
        return {"state":"incomparable","reason":"observation_unavailable","delta":None}
    return {"state":"comparable","unit":"percentage_points","before":float(a),"after":float(b),"delta":float(b-a)}


@dataclass(frozen=True, repr=False)
class Threshold:
    query: str
    id: str
    target_basis_points: int

    def __post_init__(self):
        if (not isinstance(self.query,str) or not _DIGEST.fullmatch(self.query) or not _id(self.id)
                or not _number(self.target_basis_points,1,10000)):
            raise ValueError("One exact approved observation threshold is required.")


def install_aggregate_schema(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS posthog_aggregate_observations_v1 (
            id TEXT PRIMARY KEY, query TEXT NOT NULL, body TEXT NOT NULL, checksum TEXT NOT NULL)""")
        db.execute("""CREATE INDEX IF NOT EXISTS posthog_aggregate_query_v1
            ON posthog_aggregate_observations_v1(query)""")
        db.execute("""CREATE TABLE IF NOT EXISTS posthog_local_questions_v1 (
            id TEXT PRIMARY KEY, query TEXT NOT NULL, before_aggregate TEXT NOT NULL,
            after_aggregate TEXT NOT NULL, threshold TEXT NOT NULL)""")


class PostHogFixtureObservations:
    """Owner-side fixture adapter; authorize and threshold providers resolve exact active local grants.

    No credential, provider endpoint, query text, raw event or user payload is accepted.
    Even when enabled here, only a deliberately supplied normalized offline fixture is consumed.
    """

    def __init__(self, db, authorize, threshold, clock, *, enabled=False):
        if not all(map(callable,(authorize,threshold,clock))) or type(enabled) is not bool:
            raise ValueError("An explicit offline aggregate adapter is required.")
        self.db,self._authorize,self._threshold,self._clock,self.enabled = db,authorize,threshold,clock,enabled

    def _permit(self, credential, query, *, forwarding=False):
        if not isinstance(query,Query):
            return None
        permit = self._authorize(self.db,credential,query)
        if not isinstance(permit,Permit) or permit.query.fingerprint!=query.fingerprint:
            return None
        now = self._clock()
        if not _number(now):
            return None
        if forwarding:
            return (permit,now) if self.enabled and permit.refresh and now<permit.expires_at else None
        return (permit,now) if permit.retain else None

    def ingest(self, credential, query, fixture, *, grant, generation):
        if not self.enabled or not all(map(_id,(grant,generation))):
            return _UNKNOWN.copy()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            permitted = self._permit(credential,query,forwarding=True)
            if permitted is None or (permitted[0].grant,permitted[0].generation)!=(grant,generation):
                return _UNKNOWN.copy()
            try:
                row = _normalize(query,permitted[0],fixture,permitted[1])
            except (ValueError,TypeError,OverflowError):
                return _UNKNOWN.copy()
            previous = self._get(query,row.id)
            if previous is not None:
                raw = asdict(row)
                original = asdict(previous)
                for ignored in ("retrieved_at","grant","generation"):
                    raw.pop(ignored); original.pop(ignored)
                return {"state":"duplicate","id":row.id} if raw==original else {"state":"conflict"}
            count, = self.db.execute("SELECT COUNT(*) FROM posthog_aggregate_observations_v1 WHERE query=?",
                                      (query.fingerprint,)).fetchone()
            if count>=_LIMIT:
                return {"state":"limit"}
            raw = asdict(row)
            self.db.execute("""INSERT INTO posthog_aggregate_observations_v1 VALUES (?,?,?,?)
                ON CONFLICT(id) DO NOTHING""",(row.id,query.fingerprint,_wire(raw),_digest(raw)))
            added = self.db.execute("SELECT changes()").fetchone()[0]
        return {"state":"recorded","id":row.id} if added else _UNKNOWN.copy()

    def _get(self,query,ident):
        if not isinstance(ident,str) or not _DIGEST.fullmatch(ident):
            return None
        found = self.db.execute("SELECT body,checksum FROM posthog_aggregate_observations_v1 WHERE query=? AND id=?",
                                (query.fingerprint,ident)).fetchone()
        if found is None:
            return None
        try:
            raw = json.loads(found[0])
            row = Aggregate(**raw)
            return row if _digest(raw)==found[1] and row.id==ident and row.query==query.fingerprint else None
        except (ValueError,TypeError,KeyError):
            return None

    def read(self, credential, query, ident):
        with self.db:
            self.db.execute("BEGIN")
            if self._permit(credential,query) is None:
                return None
            return self._get(query,ident)

    def consider_threshold(self, credential, query, rule_id, before_id, after_id):
        if not self.enabled or not _id(rule_id):
            return _UNKNOWN.copy()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self._permit(credential,query,forwarding=True) is None:
                return _UNKNOWN.copy()
            rule = self._threshold(self.db,credential,query,rule_id)
            if not isinstance(rule,Threshold) or rule.query!=query.fingerprint or rule.id!=rule_id:
                return _UNKNOWN.copy()
            before,after = self._get(query,before_id),self._get(query,after_id)
            if compare(before,after)["state"]!="comparable":
                return {"state":"no_question"}
            cut = Fraction(rule.target_basis_points,100)
            if not _rate(before)<cut<=_rate(after):
                return {"state":"no_question"}
            identity = _digest((query.fingerprint,rule.id,rule.target_basis_points,before.start,after.start))
            added = self.db.execute("""INSERT INTO posthog_local_questions_v1 VALUES (?,?,?,?,?)
                ON CONFLICT(id) DO NOTHING""",(identity,query.fingerprint,before.id,after.id,rule.id)).rowcount
        return {"state":"question" if added else "duplicate","id":identity,"authority":"review_only"}
