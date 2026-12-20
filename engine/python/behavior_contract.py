"""Evaluate explicit customer behavior, not authority, from typed raw records."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Behavior:
    product: str
    feature: str
    identity: str
    revision: str
    action: str
    object: str
    actor: str
    extent: str | None
    cohort: str | None
    conditions: tuple[str, ...]
    outcome: str | None
    exclusions: tuple[str, ...]
    forbidden: tuple[str, ...]
    controls: tuple[tuple[str, str], ...]
    evidence: tuple[str, ...]

    def __post_init__(self):
        def valid(value):
            return isinstance(value, str) and 1 <= len(value) <= 160 and "\x00" not in value
        def group(values):
            return isinstance(values, tuple) and len(values) <= 24 and all(map(valid, values))
        if (not all(map(valid, (self.product, self.feature, self.identity, self.revision,
                                self.action, self.object, self.actor)))
                or self.extent not in (None, "single", "next", "series")
                or self.cohort is not None and not valid(self.cohort)
                or self.outcome is not None and not valid(self.outcome)
                or not all(map(group, (self.conditions, self.exclusions, self.forbidden, self.evidence)))
                or not isinstance(self.controls, tuple) or len(self.controls) > 24
                or not all(group(pair) and len(pair) == 2 for pair in self.controls)
                or len({role for role, _ in self.controls}) != len(self.controls)):
            raise ValueError("Invalid behavior revision.")


@dataclass(frozen=True)
class Situation:
    product: str
    feature: str
    action: str
    object: str
    actor: str | None
    extent: str | None
    # None is unknown; an empty tuple is known no membership/facts.
    cohorts: tuple[str, ...] | None
    facts: tuple[str, ...] | None


def assess(rule, case, *, mode="explicit"):
    if mode not in ("explicit", "raw"):
        raise ValueError("Unsupported evaluator.")
    if (rule.product, rule.feature) != (case.product, case.feature):
        return {"state":"unavailable"}
    anchor = {"identity":rule.identity, "revision":rule.revision, "evidence":rule.evidence}
    if mode == "raw":
        return {"state":"not_evaluated", **anchor}
    if (rule.action, rule.object) != (case.action, case.object):
        return {"state":"inapplicable", "reason":"different_action", **anchor}
    if rule.extent is None or case.extent is None:
        return {"state":"unknown", "reason":"extent_not_recorded", **anchor}
    if rule.extent != case.extent:
        return {"state":"inapplicable", "reason":"different_extent", **anchor}
    if case.actor in dict(rule.controls):
        return {"state":"protected", "outcome":dict(rule.controls)[case.actor], **anchor}
    if case.actor is None:
        return {"state":"unknown", "reason":"actor_not_recorded", **anchor}
    if rule.actor != case.actor:
        return {"state":"inapplicable", "reason":"different_actor", **anchor}
    if rule.cohort is None or case.cohorts is None:
        return {"state":"unknown", "reason":"cohort_not_recorded", **anchor}
    if set(rule.exclusions).intersection(case.cohorts):
        return {"state":"unknown", "reason":"excluded_policy_not_supplied", **anchor}
    if rule.cohort != "all" and rule.cohort not in case.cohorts:
        return {"state":"inapplicable", "reason":"different_cohort", **anchor}
    if rule.conditions:
        if case.facts is None:
            return {"state":"unknown", "reason":"conditions_not_recorded", **anchor}
        if not all(condition in case.facts for condition in rule.conditions):
            return {"state":"inapplicable", "reason":"condition_not_met", **anchor}
    if rule.outcome is None:
        return {"state":"unknown", "reason":"outcome_not_recorded", **anchor}
    return {"state":"applies", "outcome":rule.outcome, "forbidden":rule.forbidden, **anchor}


def feature_reports(product, feature, reports, exception, case, *, mode="explicit"):
    """Display exact reports alongside a scoped exception, never replacing either."""
    if product != case.product or feature != case.feature:
        return {"state":"unavailable"}
    scoped = tuple(report for report in reports if (report.product, report.feature) == (product, feature))
    result = {"state":"feature", "reports":tuple({"revision":report.revision,
              "outcome":report.outcome, "evidence":report.evidence} for report in scoped)}
    if exception is not None:
        result["exception"] = assess(exception, case, mode=mode)
    return result
