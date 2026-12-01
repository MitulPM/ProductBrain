"""Internal, JSON-shaped knowledge attributes. No persistence or v1 integration."""

import math
import re
from datetime import date
from types import MappingProxyType

from .vocabulary import ENTITIES

# Attributes are optional and nullable unless a nested validator states otherwise.
_FIELDS = {
    "product": {"business_context": "text"},
    "strategy": {"intent": "text", "planning_window": "window"},
    "objective": {"intended_outcome": "text", "success_criterion": "text", "target": "target"},
    "persona": {"characteristics": "text", "behavioral_context": "text"},
    "segment": {"membership_definition": "text", "inclusion_criteria": "text", "exclusion_criteria": "text"},
    "user_segment": {"membership_definition": "text", "inclusion_criteria": "text", "exclusion_criteria": "text"},
    "journey": {"user_objective": "text", "journey_context": "text"},
    "need": {"desired_outcome": "text"},
    "pain_point": {"difficulty": "text", "experience_context": "text"},
    "problem": {"problem_statement": "text"},
    "opportunity": {"opportunity_statement": "text", "expected_benefit": "estimate", "effort": "estimate",
                    "limitations": "text"},
    "decision": {"chosen_direction": "text"},
    "assumption": {"belief_statement": "text", "assessment": "assessment"},
    "hypothesis": {"testable_expectation": "text"},
    "source_document": {"classification": "text", "source_ref": "reference"},
    "evidence": {"classification": "text", "source_ref": "reference", "limitations": "text"},
    "observation": {"finding": "text", "observation_context": "text", "measurement": "observed"},
    "feature": {"intended_behavior": "text"},
    "initiative": {"intended_improvement": "text", "planning_window": "window"},
    "requirement": {"requirement_statement": "text", "acceptance_context": "text"},
    "experiment": {"test_design": "text", "success_criterion": "text", "execution_context": "text"},
    "metric": {"measurement_definition": "text", "unit": "unit", "denominator_definition": "text"},
    "outcome": {"result_summary": "text", "measurement": "observed"},
    "team": {"responsibility": "text"},
    "workflow": {"process_purpose": "text", "operational_context": "text"},
    "risk": {"risk_statement": "text", "potential_consequence": "text"},
    "release": {"release_label": "text", "release_context": "text"},
}
# Expose immutable field maps to schema tooling.
ENTITY_ATTRIBUTES = MappingProxyType({
    key: MappingProxyType(fields) for key, fields in _FIELDS.items()
})
ENTITY_TYPES = frozenset(entity.id for entity in ENTITIES)

SCOPE_AXES = MappingProxyType({
    "product_area": "classification",
    "customer_segment": "reference",
    "user_segment": "reference",
    "cohort": "context",
    "geography": "classification",
    "platform": "classification",
    "release": "reference",
    "plan": "classification",
    "workflow": "reference",
    "operating_context": "context",
})
SCOPE_STATES = ("unspecified", "universal", "restricted")
UNITS = ("count", "percent", "percentage_points", "ratio", "currency",
         "seconds", "minutes", "hours", "days", "person_days")
MEASUREMENT_KINDS = ("baseline", "target", "estimate", "observation", "unknown")
ASSESSMENTS = ("untested", "supported", "challenged", "mixed")
CLASSIFICATION_PATTERN = r"[a-z0-9][a-z0-9_-]{0,95}"
REFERENCE_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.:#-]{0,191}"


def _require(condition, path, message):
    if not condition:
        raise ValueError(f"{path}: {message}")


def _object(value, required, optional, path):
    _require(isinstance(value, dict), path, "expected an object")
    _require(set(required) <= value.keys(), path, "missing required fields")
    _require(value.keys() <= set(required) | set(optional), path, "unexpected fields")


def _text(value, path):
    _require(isinstance(value, str) and bool(value.strip()), path, "expected non-empty text")


def _reference(value, path):
    _require(isinstance(value, str) and re.fullmatch(REFERENCE_PATTERN, value),
             path, "expected an opaque identifier")


def _classification(value, path):
    _require(isinstance(value, str) and re.fullmatch(CLASSIFICATION_PATTERN, value),
             path, "expected a lowercase classification token")


def _choice(value, options, path):
    _require(value in options, path, "unsupported value")


def validate_applicability(scope):
    """Validate an optional scope without assigning defaults or evaluating it."""
    if scope is None:
        return
    _object(scope, ("state",), ("include", "exclude"), "applicability")
    state = scope["state"]
    _choice(state, SCOPE_STATES, "applicability.state")
    if state != "restricted":
        _require(set(scope) == {"state"}, "applicability", "conditions require restricted scope")
        return
    _require(len(scope) > 1, "applicability", "restricted scope requires a condition")
    values = {}
    for clause in ("include", "exclude"):
        if clause not in scope:
            continue
        conditions = scope[clause]
        _object(conditions, (), SCOPE_AXES, f"applicability.{clause}")
        _require(bool(conditions), f"applicability.{clause}", "empty condition set")
        for axis, options in conditions.items():
            path = f"applicability.{clause}.{axis}"
            _require(isinstance(options, list) and bool(options), path, "expected a non-empty list")
            check = {"reference": _reference, "classification": _classification, "context": _text}[SCOPE_AXES[axis]]
            for option in options:
                check(option, path)
            option_set = set(options)
            _require(len(option_set) == len(options), path, "duplicate values")
            if clause == "include":
                values[axis] = option_set
            else:
                _require(not option_set.intersection(values.get(axis, ())), path,
                         "the same value is included and excluded")


def _window(value, path):
    _object(value, ("start", "end"), (), path)
    dates = []
    for key in ("start", "end"):
        day = value[key]
        _require(isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day),
                 f"{path}.{key}", "expected YYYY-MM-DD")
        try:
            dates.append(date.fromisoformat(day))
        except ValueError:
            raise ValueError(f"{path}.{key}: invalid calendar date") from None
    _require(dates[0] <= dates[1], path, "start must precede or equal end")


def _number(value, path):
    _require(type(value) is int or (type(value) is float and math.isfinite(value)),
             path, "expected a finite number")


def _measure_value(value, unit, path):
    _number(value, path)
    if unit == "count":
        _require(type(value) is int and value >= 0, path, "expected a non-negative integer count")
    if unit == "percent":
        _require(0 <= value <= 100, path, "percentage must be between 0 and 100")
    if unit in ("seconds", "minutes", "hours", "days", "person_days"):
        _require(value >= 0, path, "duration or effort cannot be negative")


def _bounds(value, unit, path, *, interval=False):
    _object(value, ("lower", "upper"), ("level_percent",) if interval else (), path)
    for key in ("lower", "upper"):
        _measure_value(value[key], unit, f"{path}.{key}")
    _require(value["lower"] <= value["upper"], path, "lower exceeds upper")
    if value.get("level_percent") is not None:
        level = value["level_percent"]
        _number(level, f"{path}.level_percent")
        _require(0 < level < 100, f"{path}.level_percent", "expected level between 0 and 100")


def validate_measurement(measurement, *, kinds=MEASUREMENT_KINDS, path="measurement"):
    """Validate a reported or planned measurement without computing or comparing values."""
    fields = ("value", "range", "confidence_interval", "unit", "currency", "metric_ref", "source_ref",
              "numerator", "denominator", "population", "window", "definition", "method", "limitations")
    _object(measurement, ("kind",), fields, path)
    kind = measurement["kind"]
    _choice(kind, kinds, f"{path}.kind")
    for key in ("metric_ref", "source_ref"):
        if measurement.get(key) is not None:
            _reference(measurement[key], f"{path}.{key}")
    for key in ("definition", "method", "limitations"):
        if measurement.get(key) is not None:
            _text(measurement[key], f"{path}.{key}")
    if measurement.get("population") is not None:
        validate_applicability(measurement["population"])
    if measurement.get("window") is not None:
        _window(measurement["window"], f"{path}.window")
    unit = measurement.get("unit")
    if unit is not None:
        _choice(unit, UNITS, f"{path}.unit")
    currency = measurement.get("currency")
    if unit == "currency" or currency is not None:
        _require(unit == "currency" and isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency),
                 f"{path}.currency", "currency unit requires a three-letter currency code")
    value, bounds = measurement.get("value"), measurement.get("range")
    interval = measurement.get("confidence_interval")
    numerator, denominator = measurement.get("numerator"), measurement.get("denominator")
    if kind == "unknown":
        _require(all(item is None for item in (value, bounds, interval, numerator, denominator)),
                 path, "unknown cannot carry numerical results")
    else:
        _require((value is None) != (bounds is None) and unit is not None, path,
                 "known measurement requires a unit and either a value or a range")
    if value is not None:
        _measure_value(value, unit, f"{path}.value")
    if bounds is not None:
        _bounds(bounds, unit, f"{path}.range")
    if interval is not None:
        _require(value is not None, f"{path}.confidence_interval", "requires a point value")
        _bounds(interval, unit, f"{path}.confidence_interval", interval=True)
    for key, item, minimum in (("numerator", numerator, 0), ("denominator", denominator, 1)):
        if item is not None:
            _require(unit in ("percent", "ratio", "count") and type(item) is int and item >= minimum,
                     f"{path}.{key}", "expected a valid count for this unit")
    if unit == "percent" and numerator is not None and denominator is not None:
        _require(numerator <= denominator, path, "percent numerator exceeds its denominator")


MEASUREMENT_ATTRIBUTES = MappingProxyType({
    "target": ("target", "unknown"),
    "estimate": ("estimate", "unknown"),
    "observed": ("observation", "baseline", "unknown"),
})


def validate_attributes(entity_type, attributes, *, applicability=None):
    """Raise ValueError on invalid internal input. Never mutate the payload."""
    _require(isinstance(entity_type, str) and entity_type in ENTITY_TYPES | {"entity"},
             "entity_type", "unsupported type")
    fields = ENTITY_ATTRIBUTES.get(entity_type, {})
    _object(attributes, (), fields, "attributes")
    validate_applicability(applicability)
    for key, value in attributes.items():
        if value is None:
            continue
        path = f"attributes.{key}"
        kind = fields[key]
        if kind in MEASUREMENT_ATTRIBUTES:
            validate_measurement(value, kinds=MEASUREMENT_ATTRIBUTES[kind], path=path)
        elif kind == "assessment":
            _choice(value, ASSESSMENTS, path)
        elif kind == "unit":
            _choice(value, UNITS, path)
        else:
            {"text": _text, "reference": _reference, "window": _window}[kind](value, path)
