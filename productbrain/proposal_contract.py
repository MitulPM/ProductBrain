"""Generate the structural schema for the standalone v2 proposal boundary."""

from . import attributes as a, proposals
from .temporal import LIFECYCLES

MAX_BYTES = 2_000_000
MAX_SOURCE_BYTES = 80_000
MAX_SOURCE_TOTAL = 1_600_000
MAX_DEPTH = 14
MAX_ARRAY = 500
MAX_DIAGNOSTICS = 32
ROW_LIMITS = {
    "sources": 100, "evidence_references": 500, "entities": 100,
    "entity_revisions": 100, "claims": 100, "relations": 100, "lineage": 100,
}

ID = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:#-]{0,191}$(?![\s\S])"}
HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$(?![\\s\\S])"}
DATE = {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$(?![\s\S])"}
INSTANT = {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$(?![\s\S])"}
NUMBER = {"type": "number"}
COUNT = {"type": "integer", "minimum": 0, "maximum": 2**53 - 1}


def obj(required=(), **fields):
    return {"type": "object", "properties": fields, "required": list(required),
            "additionalProperties": False}


def arr(item, limit, minimum=0):
    return {"type": "array", "items": item, "maxItems": limit, "minItems": minimum}


def choice(*values):
    return {"enum": list(values)}


def text(limit):
    return {"type": "string", "maxLength": limit, "minLength": 1, "pattern": r"\S"}


def ref(name):
    return {"$ref": f"#/$defs/{name}"}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def schema_v2():
    """Return a deterministic Draft 2020-12 schema.

    The portable validator interprets the small subset emitted here, then
    applies accepted canonical code to rules outside structural JSON Schema.
    """
    types = choice(*sorted(proposals.ENTITY_TYPES))
    statuses = choice("source_explicit", "inferred")
    when = {"anyOf": [DATE, INSTANT]}
    notes = nullable(text(1200))
    evidence = arr(ID, 5, 1)
    subject_ref = ref("record_reference")
    unit = choice(*a.UNITS)
    conditions = obj(**{
        axis: arr(ID if kind == "reference" else
                  {**text(96), "pattern": r"^[a-z0-9][a-z0-9_-]{0,95}$(?![\s\S])"} if kind == "classification"
                  else text(300), 32, 1)
        for axis, kind in a.SCOPE_AXES.items()
    }) | {"minProperties": 1}
    defs = {
        "record_reference": {"anyOf": [
            obj(("kind", "id"), kind=choice("local"), id=ID),
            obj(("kind", "id", "product_id"), kind=choice("workspace"), id=ID,
                product_id=ID, source_id=ID, entity_type=types),
        ]},
        "applicability": {"anyOf": [
            obj(("state",), state=choice("unspecified", "universal")),
            obj(("state",), state=choice("restricted"), include=conditions, exclude=conditions)
            | {"minProperties": 2},
        ]},
        "interval": obj(("precision", "start", "end"), precision=choice("day", "instant"),
                        start={"anyOf": [when, choice("open", "unknown")]},
                        end={"anyOf": [when, choice("open", "unknown")]},
                        event={"type": "boolean"}),
        "window": obj(("start", "end"), start=DATE, end=DATE),
    }
    def measurement(kinds):
        return obj(("kind",), kind=choice(*kinds), value=nullable(NUMBER),
                   range=nullable(obj(("lower", "upper"), lower=NUMBER, upper=NUMBER)),
                   confidence_interval=nullable(obj(("lower", "upper"), lower=NUMBER, upper=NUMBER,
                                                    level_percent=nullable(NUMBER))),
                   unit=nullable(unit), currency=nullable({"type": "string", "pattern": "^[A-Z]{3}$(?![\\s\\S])"}),
                   metric_ref=nullable(ID), source_ref=nullable(ID), numerator=nullable(COUNT),
                   denominator=nullable(COUNT | {"minimum": 1}), population=nullable(ref("applicability")),
                   window=nullable(ref("window")), definition=notes, method=notes, limitations=notes)

    field_schemas = {"text": text(1200), "window": ref("window"), "reference": ID,
                     "unit": unit, "assessment": choice(*a.ASSESSMENTS)}
    for kind, kinds in a.MEASUREMENT_ATTRIBUTES.items():
        defs[kind + "_measurement"] = measurement(kinds)
        field_schemas[kind] = ref(kind + "_measurement")

    entity_revisions = []
    for entity_type, fields in sorted(a.ENTITY_ATTRIBUTES.items()):
        attr_name = entity_type + "_attributes"
        defs[attr_name] = obj(**{key: nullable(field_schemas[kind]) for key, kind in fields.items()})
        revision = obj(("item_id", "revision_id", "entity", "entity_type", "evidence"),
                       item_id=ID, revision_id=ID, entity=subject_ref, entity_type=choice(entity_type),
                       previous=subject_ref, attributes=ref(attr_name),
                       name=text(160), description=notes, applicability=nullable(ref("applicability")),
                       effective=nullable(ref("interval")), evidence=evidence)
        if entity_type in LIFECYCLES:
            revision["properties"]["lifecycle"] = nullable(choice(*LIFECYCLES[entity_type]))
        entity_revisions.append(revision)

    defs.update({
        "source": obj(("item_id", "source_id", "version_id", "relative_path", "content", "sha256", "source_kind"),
                      item_id=ID, source_id=ID, version_id=ID, relative_path=text(300),
                      content=text(MAX_SOURCE_BYTES), sha256=HASH,
                      source_kind=choice(*sorted(proposals.SOURCE_TYPES)),
                      synthetic={"type": "boolean"}, title=text(160), effective=nullable(ref("interval")),
                      source_reported_at=nullable(when), previous=subject_ref),
        "evidence": obj(("item_id", "source", "locator", "quote"), item_id=ID, source=subject_ref,
                        locator={"anyOf": [
                            obj(("kind", "start_line", "end_line"), kind=choice("line_range"),
                                start_line=COUNT | {"minimum": 1}, end_line=COUNT | {"minimum": 1}),
                            obj(("kind",), kind=choice("$.text")),
                        ]}, quote={"type": "string", "maxLength": 1200}, quote_sha256=HASH),
        "entity": obj(("item_id", "entity_id", "type", "name", "evidence"),
                      item_id=ID, entity_id=ID, type=types, name=text(160),
                      description=notes, evidence=evidence),
        "entity_revision": {"anyOf": entity_revisions},
        "claim": obj(("item_id", "claim_id", "subject", "statement", "epistemic_status", "evidence"),
                     item_id=ID, claim_id=ID, subject=subject_ref, statement=text(1200),
                     epistemic_status=choice(*sorted(proposals.STATUSES["claims"])), evidence=evidence,
                     effective=nullable(ref("interval")), applicability=nullable(ref("applicability"))),
        "relation": obj(("item_id", "relation_id", "subject", "object", "predicate", "epistemic_status", "evidence"),
                        item_id=ID, relation_id=ID, subject=subject_ref, object=subject_ref,
                        predicate=choice(*sorted(proposals.RELATION_TYPES)), epistemic_status=statuses,
                        evidence=evidence, effective=nullable(ref("interval")),
                        applicability=nullable(ref("applicability"))),
        "lineage": obj(("item_id", "kind", "subject", "related"), item_id=ID,
                       kind=choice("same_revision", "revision", "correction", "repeated", "derived", "independent", "unknown"),
                       subject=ID, related=ID, basis=evidence, uncertainty=notes,
                       effective=nullable(ref("interval"))),
    })
    fields = {key: arr(ref(name), ROW_LIMITS[key]) for key, name in (
        ("sources", "source"), ("evidence_references", "evidence"), ("entities", "entity"),
        ("entity_revisions", "entity_revision"), ("claims", "claim"), ("relations", "relation"),
        ("lineage", "lineage"),
    )}
    root = obj(("schema_version", "proposal_id", "product_id", "scope"), schema_version=choice("2.0"),
               proposal_id=ID, product_id=ID, base_revision=ID,
               scope=obj(("root_label", "allowed_paths"), root_label=text(160),
                         allowed_paths=arr(text(300), 100, 1)), **fields)
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "ProductBrain graph proposal v2",
            **root, "$defs": defs}
