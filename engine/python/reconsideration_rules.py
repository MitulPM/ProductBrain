"""Evaluate approved metric thresholds without scheduling, fetching or changing policy."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import re

KEY = re.compile(r"[A-Za-z0-9:_-]{1,120}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
OPS = {"gt": lambda a,b: a>b, "gte": lambda a,b: a>=b, "lt": lambda a,b: a<b, "lte": lambda a,b: a<=b}
DAY = 86400
LIMIT = 512


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _integer(value):
    return type(value) is int and -(2**53-1) <= value <= 2**53-1


def _time(value):
    return _integer(value) and value >= 0


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",",":")).encode()).hexdigest()


@dataclass(frozen=True)
class Basis:
    workspace: str
    product: str
    metric: str
    definition: str
    cohort: str
    population: str
    source: str
    unit: str
    authority_epoch: str
    window_kind: str
    period: int
    alignment: int
    minimum_denominator: int | None

    def __post_init__(self):
        text = (self.workspace,self.product,self.metric,self.definition,self.cohort,
                self.population,self.source,self.unit,self.authority_epoch,self.window_kind)
        if (not all(_matches(KEY, value) for value in text)
                or not _time(self.alignment) or not _integer(self.period) or not 1 <= self.period <= 366*DAY
                or (self.minimum_denominator is not None and
                    (not _integer(self.minimum_denominator) or self.minimum_denominator <= 0))):
            raise ValueError("An exact approved aggregate basis is required.")


@dataclass(frozen=True)
class Rule:
    id: str
    basis: Basis
    decision_revision: str
    reasoning_ref: str
    open_op: str
    threshold: int
    reset_op: str
    reset: int

    def __post_init__(self):
        if (not isinstance(self.basis, Basis)
                or not all(_matches(KEY, value) for value in (self.id,self.decision_revision,self.reasoning_ref))
                or not isinstance(self.open_op, str) or not isinstance(self.reset_op, str)
                or self.open_op not in OPS or self.reset_op not in OPS
                or self.open_op[0] == self.reset_op[0]
                or not _integer(self.threshold) or not _integer(self.reset)
                or (self.open_op.startswith("g") and self.reset > self.threshold)
                or (self.open_op.startswith("l") and self.reset < self.threshold)
                or (self.reset == self.threshold and self.open_op.endswith("e") and self.reset_op.endswith("e"))):
            raise ValueError("The threshold and reset must be explicit and nonoverlapping.")

    @property
    def fingerprint(self):
        return _digest(asdict(self))


@dataclass(frozen=True)
class Aggregate:
    basis: Basis
    start: int
    end: int
    recorded: int
    complete: bool
    suppressed: bool
    value: int | None
    denominator: int | None
    proof: str


@dataclass(frozen=True)
class Event:
    state: str
    episode: str
    rule: str
    end: int
    proof: str
    reasoning_ref: str
    receipt: str


@dataclass(frozen=True)
class Watch:
    rule: str
    events: tuple[Event,...] = ()
    active: str | None = None
    last_end: int | None = None
    last_proof: str | None = None
    armed: bool = False


def evaluate(watch, rule, aggregate, *, now, enabled, approved, permitted):
    """Evaluate trusted local evidence, without publishing or accepting a decision.

    The approved and permitted callbacks resolve the live owner rule and exact
    authorized aggregate. An ordinary transport must not expose writes here.
    """
    if (not isinstance(watch, Watch) or not isinstance(rule, Rule) or type(enabled) is not bool
            or not _time(now) or not callable(approved) or not callable(permitted)):
        raise ValueError("A scoped evaluation is required.")

    def result(status, next_watch=watch, event=None):
        return {"watch":next_watch,"status":status,"event":event,"policy_changed":False}

    def changed(status, episode, next_watch):
        raw = (status,episode,rule.fingerprint,aggregate.end,aggregate.proof,rule.reasoning_ref)
        event = Event(*raw,_digest(raw))
        return result(status,replace(next_watch,events=(*watch.events,event)),event)

    if not enabled:
        return result("suspended")
    if watch.rule != rule.fingerprint or approved(rule) is not True:
        return result("review-required")
    if not isinstance(aggregate, Aggregate) or aggregate.basis != rule.basis or permitted(aggregate) is not True:
        return result("unavailable")
    basis = rule.basis
    if (aggregate.complete is not True or aggregate.suppressed is not False or not _integer(aggregate.value)
            or not all(map(_time,(aggregate.start,aggregate.end,aggregate.recorded)))
            or not basis.alignment <= aggregate.start < aggregate.end <= aggregate.recorded <= now
            or aggregate.end-aggregate.start != basis.period or (aggregate.start-basis.alignment)%basis.period
            or not _matches(DIGEST,aggregate.proof)
            or (basis.minimum_denominator is not None and
                (not _integer(aggregate.denominator) or aggregate.denominator < basis.minimum_denominator))):
        return result("waiting-for-complete-evidence")
    if watch.last_end is not None:
        if aggregate.end < watch.last_end:
            return result("historical-only")
        if aggregate.end == watch.last_end:
            return result("duplicate" if aggregate.proof == watch.last_proof else "review-required")
    if len(watch.events) >= LIMIT:
        return result("history-capacity-requires-review")
    next_watch = replace(watch,last_end=aggregate.end,last_proof=aggregate.proof)
    reset = OPS[rule.reset_op](aggregate.value,rule.reset)
    crossed = OPS[rule.open_op](aggregate.value,rule.threshold)
    if watch.active and reset:
        return changed("reset",watch.active,replace(next_watch,active=None,armed=True))
    if watch.active:
        return result("still-open",next_watch)
    if watch.armed and crossed:
        episode = _digest((rule.fingerprint,aggregate.end,aggregate.proof))
        return changed("open",episode,replace(next_watch,active=episode,armed=False))
    if reset:
        return result("baseline-recorded",replace(next_watch,armed=True))
    return result("awaiting-proven-crossing" if crossed else "no-change",next_watch)
