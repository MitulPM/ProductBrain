"""Compare two authorized exact claims without ranking or changing policy."""
from dataclasses import dataclass

if __package__:
    from .evidence_provenance import PassageKey
    from .history_clock import instant, key
else:
    from evidence_provenance import PassageKey
    from history_clock import instant, key


@dataclass(frozen=True)
class Claim:
    product: str
    predicate: str
    revision: str
    cohort: frozenset[str] | None
    start: str | None
    end: str | None
    recorded: str
    unit: str | None
    polarity: bool | None
    passage: PassageKey

    def __post_init__(self):
        for field in (self.product, self.predicate, self.revision):
            key(field)
        if self.cohort is not None:
            if type(self.cohort) is not frozenset or not 1 <= len(self.cohort) <= 64:
                raise ValueError("Use explicit canonical audience members.")
            for member in self.cohort:
                key(member)
        instant(self.recorded)
        if self.start is not None:
            instant(self.start)
        if self.end is not None:
            instant(self.end)
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("The observation interval is invalid.")
        if self.unit is not None:
            key(self.unit)
        if self.polarity is not None and type(self.polarity) is not bool:
            raise ValueError("Use an explicit claim polarity.")
        p = self.passage
        if (not isinstance(p, PassageKey) or type(p.first) is not int or type(p.last) is not int
                or not 1 <= p.first <= p.last <= 20000):
            raise ValueError("An exact line span is required.")
        key(p.reference)


@dataclass(frozen=True)
class Proof:
    authority: str  # observation, approved_rule, or check; not an ordering
    origin: str | None

    def __post_init__(self):
        if self.authority not in ("observation", "approved_rule", "check"):
            raise ValueError("An explicit source role is required.")
        if self.origin is not None:
            key(self.origin)


def compare_claims(product, left, right, *, known_at, verify, enabled=True):
    """Read two caller-authorized identities; verify must check exact current bytes/access.

    Claim inputs come from a scoped repository projection, not raw IPC. A
    denied input never yields partial metadata. This method exercises no writer.
    """
    key(product)
    known_at = instant(known_at)
    if type(enabled) is not bool or not callable(verify):
        raise ValueError("An exact verification callback is required.")
    if any(not isinstance(c, Claim) or c.product != product or c.recorded > known_at for c in (left, right)):
        return {"state":"unavailable"}
    a, b = (verify(product, c.revision, c.passage) for c in (left, right))
    if not isinstance(a, Proof) or not isinstance(b, Proof):
        return {"state":"unavailable"}

    def item(c, proof):
        return {"revision":c.revision, "reference":c.passage.reference, "start_line":c.passage.first,
                "end_line":c.passage.last,"authority":proof.authority}

    pair = sorted((item(left,a), item(right,b)), key=lambda x:(x["revision"],x["reference"],x["start_line"],x["end_line"]))
    independence = ("unknown" if a.origin is None or b.origin is None
                    else "shared" if a.origin == b.origin else "distinct_recorded_origins")
    shared = {"passages":pair,"source_independence":independence,"ranking":None,"policy_changed":False}
    if not enabled:
        return {"state":"unranked",**shared}
    dimensions = {
        "predicate":"same" if left.predicate == right.predicate else "different",
        "audience":"unknown" if left.cohort is None or right.cohort is None
            else "overlaps" if left.cohort & right.cohort else "disjoint",
        "time":"unknown" if not all((left.start,left.end,right.start,right.end))
            else "overlaps" if max(left.start,right.start) < min(left.end,right.end) else "disjoint",
        "unit":"unknown" if left.unit is None or right.unit is None
            else "same" if left.unit == right.unit else "different",
    }
    if "disjoint" in dimensions.values() or "different" in dimensions.values():
        state = "different_context"
    elif "unknown" in dimensions.values() or left.polarity is None or right.polarity is None:
        state = "unresolved"
    elif left.polarity != right.polarity:
        state = "open_question"
    else:
        state = "same_claim"
    return {"state":state,"comparison":dimensions,**shared,
            "next":"prepare_review_only" if state == "open_question" else None}
