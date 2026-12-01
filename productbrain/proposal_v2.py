"""Standalone proposal validation. This module does not open stores or source paths."""

import json
import math
import re
from datetime import date, datetime
from pathlib import PurePosixPath

from . import attributes, evidence, proposals, relationships, temporal
from .proposal_contract import (
    MAX_ARRAY, MAX_BYTES, MAX_DEPTH, MAX_DIAGNOSTICS, MAX_SOURCE_BYTES,
    MAX_SOURCE_TOTAL, ROW_LIMITS, schema_v2,
)

SCHEMA = schema_v2()


def _pointer(parent, key):
    return parent + "/" + str(key).replace("~", "~0").replace("/", "~1")[:96]


def _violation(value, schema, path=""):
    """First structural error for the JSON Schema subset emitted by schema_v2."""
    if "$ref" in schema:
        return _violation(value, SCHEMA["$defs"][schema["$ref"].split("/")[-1]], path)
    if "anyOf" in schema:
        branches = schema["anyOf"]
        if isinstance(value, dict):
            matching = [branch for branch in branches if any(
                "enum" in field and value.get(key) in field["enum"]
                for key, field in branch.get("properties", {}).items()
            )]
            branches = matching or branches
        failures = []
        for branch in branches:
            failure = _violation(value, branch, path)
            if failure is None:
                return None
            failures.append(failure)
        return failures[0] if len(failures) == 1 else (path, "Value does not match a supported shape.")
    kind = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "null": type(None), "boolean": bool}
    if kind is not None:
        allowed = types[kind]
        if (type(value) not in (allowed if isinstance(allowed, tuple) else (allowed,))
                and not (kind == "integer" and type(value) is float and value.is_integer())):
            return path, f"Expected {kind}."
    if "enum" in schema and value not in schema["enum"]:
        return path, "Value is outside the supported enumeration."
    if kind == "object":
        fields = schema["properties"]
        for key in schema["required"]:
            if key not in value:
                return _pointer(path, key), "Required field is missing."
        if value.keys() - fields.keys():
            return path, "Unexpected field. Use only documented properties."
        if len(value) < schema.get("minProperties", 0):
            return path, "Required condition is missing."
        for key in fields:
            if key in value and (failure := _violation(value[key], fields[key], _pointer(path, key))):
                return failure
    elif kind == "array":
        if not schema["minItems"] <= len(value) <= schema["maxItems"]:
            return path, f"Expected {schema['minItems']}–{schema['maxItems']} items."
        for i, item in enumerate(value):
            if failure := _violation(item, schema["items"], _pointer(path, i)):
                return failure
    elif kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_BYTES):
            return path, "Text length is outside the allowed range."
        if "pattern" in schema and not re.search(schema["pattern"], value):
            return path, "Text does not match the required format."
    elif kind in ("integer", "number"):
        if not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
            return path, "Number is outside the allowed range."
    return None


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("Non-JSON numeric constant")


def _resource_check(value):
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise ValueError("Maximum JSON nesting exceeded.")
        if isinstance(node, dict):
            for key in node:
                key.encode("utf-8")
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            if len(node) > MAX_ARRAY:
                raise ValueError("Maximum array length exceeded.")
            stack.extend((v, depth + 1) for v in node)
        elif isinstance(node, str):
            node.encode("utf-8")
        elif isinstance(node, float) and not math.isfinite(node):
            raise ValueError("Non-finite number.")


def _result(diagnostics, dependencies=None, fingerprint=None):
    severities = {entry["severity"] for entry in diagnostics}
    status = ("invalid" if "error" in severities else "requires_workspace_verification"
              if "workspace" in severities else "valid")
    return {"status": status, "diagnostics": diagnostics, "dependencies": dependencies or {},
            "content_sha256": fingerprint}


def _diagnostic(code, path, message, *, item=None, severity="error"):
    return {"code": code, "path": path or "", "message": message, "severity": severity,
            **({"item_id": item} if item is not None else {})}


def validate(payload: bytes):
    """Dispatch portable JSON bytes. Production CLI and HTTP remain v1-only."""
    if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_BYTES:
        return _result([_diagnostic("PAYLOAD_LIMIT", "", "Send 1–2,000,000 UTF-8 JSON bytes.")])
    try:
        document = json.loads(payload.decode("utf-8"), object_pairs_hook=_strict_object,
                              parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return _result([_diagnostic("INVALID_JSON", "", "Send UTF-8 JSON without duplicate keys or invalid numbers.")])
    if not isinstance(document, dict) or document.get("schema_version") not in ("1.0", "2.0"):
        return _result([_diagnostic("UNSUPPORTED_VERSION", "/schema_version", "Use explicit version 1.0 or 2.0.")])
    if document["schema_version"] == "1.0":
        return proposals.validate(document)
    try:
        _resource_check(document)
    except (ValueError, UnicodeError):
        return _result([_diagnostic("STRUCTURAL_LIMIT", "", "Check depth, array lengths, UTF-8 and finite numbers.")])
    if failure := _violation(document, SCHEMA):
        path, message = failure
        parts = path.split("/")
        item = None
        if len(parts) > 2 and parts[1] in ROW_LIMITS and parts[2].isdigit():
            row = document[parts[1]][int(parts[2])]
            if isinstance(row, dict) and proposals._identifier(row.get("item_id")):
                item = row["item_id"]
        return _result([_diagnostic("INVALID_SHAPE", path, message, item=item)])
    return _Validation(document).run(evidence.fingerprint(payload))


def _instant_or_day(value):
    return date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value.replace("Z", "+00:00"))


def _effective(value):
    if value is None:
        return None
    def boundary(raw):
        if raw == "unknown":
            return temporal.UNKNOWN
        if raw == "open":
            return temporal.OPEN
        return _instant_or_day(raw)

    return temporal.Interval(value["precision"], boundary(value["start"]),
                             boundary(value["end"]), value.get("event", False))


class _Validation:
    def __init__(self, document):
        self.document = document
        self.items = {}
        self.diagnostics = []
        self.dependencies = {}
        self.sources = {}
        self.references = {}
        self.loci = set()
        self.previous = {}

    def add(self, code, path, message, item=None, severity="error"):
        if len(self.diagnostics) < MAX_DIAGNOSTICS - 1:
            self.diagnostics.append(_diagnostic(code, path, message, item=item, severity=severity))
        elif len(self.diagnostics) < MAX_DIAGNOSTICS:
            self.diagnostics.append(_diagnostic("DIAGNOSTICS_LIMIT", "", "Fix reported issues and validate again.",
                                               severity=severity))
        elif severity == "error":
            self.diagnostics[-1]["severity"] = "error"

    def register(self):
        ids = {"sources": "version_id", "entities": "entity_id", "entity_revisions": "revision_id",
               "claims": "claim_id", "relations": "relation_id"}
        identities = set()
        for category in ROW_LIMITS:
            for i, row in enumerate(self.document.get(category, [])):
                item = row["item_id"]
                path = f"/{category}/{i}"
                if item in self.items:
                    self.add("DUPLICATE_ITEM", path + "/item_id", "Use a distinct proposal item ID.", item)
                    continue
                if category in ids:
                    key = (category, row[ids[category]])
                    if key in identities:
                        self.add("DUPLICATE_IDENTITY", path, "Identity is already declared in this category.", item)
                    identities.add(key)
                self.items[item] = (category, row, path)
                self.dependencies[item] = set()

    def lookup(self, ref, category, item, path):
        if ref["kind"] == "workspace":
            if ref["product_id"] != self.document["product_id"]:
                self.add("PRODUCT_BOUNDARY", path, "Workspace reference must declare the proposal product.", item)
                return None
            metadata = {"entities": {"entity_type"}, "sources": {"source_id"}}.get(category, set())
            if ref.keys() - {"kind", "id", "product_id"} != metadata:
                self.add("REFERENCE_METADATA", path, "Supply only the reference metadata required for this category.", item)
                return None
            self.add("WORKSPACE_REFERENCE", path, "Verify exact identity, category and access against the workspace.",
                     item, "workspace")
            return None
        target = self.items.get(ref["id"])
        if not target or target[0] != category:
            self.add("INVALID_REFERENCE", path, "Reference must name a declared item in the expected category.", item)
            return None
        self.dependencies[item].add(ref["id"])
        return target[1]

    def evidence_links(self, refs, item, path):
        if len(refs) != len(set(refs)):
            self.add("DUPLICATE_EVIDENCE_LINK", path, "Cite each passage once per item.", item)
        for i, reference in enumerate(refs):
            self.lookup({"kind": "local", "id": reference}, "evidence_references", item, _pointer(path, i))

    def source(self, row, item, path):
        allowed = self.document["scope"]["allowed_paths"]
        label = row["relative_path"]
        if (not proposals._path(label) or PurePosixPath(label).suffix.lower() not in {".md", ".markdown", ".txt"}
                or not any(label == root or root.endswith("/") and label.startswith(root) for root in allowed)):
            self.add("SOURCE_PATH", path + "/relative_path", "Supply an allowed relative Markdown or text label.", item)
        content = row["content"].encode("utf-8")
        if len(content) > MAX_SOURCE_BYTES:
            self.add("SOURCE_LIMIT", path + "/content", "Split the supplied source into authorized bounded snapshots.", item)
        if row["sha256"] != evidence.fingerprint(content):
            self.add("SOURCE_HASH_MISMATCH", path + "/sha256", "Hash the exact supplied UTF-8 bytes.", item)
        self.sources[item] = evidence.SourceRevision(row["source_id"], row["version_id"], content, row["sha256"])
        if row.get("source_reported_at"):
            _instant_or_day(row["source_reported_at"])
        previous = row.get("previous")
        if previous:
            prior = self.lookup(previous, "sources", item, path + "/previous")
            if previous["kind"] == "local":
                self.previous[item] = previous["id"]
            prior_source = prior["source_id"] if prior else previous.get("source_id")
            if prior_source is not None and prior_source != row["source_id"]:
                self.add("REVISION_IDENTITY", path + "/previous", "Revision must identify the same logical source.", item)
            if previous["kind"] == "workspace" and previous["id"] == row["version_id"]:
                self.add("REVISION_CYCLE", path + "/previous", "An immutable version cannot revise itself.", item)

    def passage(self, row, item, path):
        ref = row["source"]
        self.lookup(ref, "sources", item, path + "/source")
        source = self.sources.get(ref["id"]) if ref["kind"] == "local" else None
        locator = evidence.Locator(**row["locator"])
        if locator.kind == "$.text" and ref["kind"] != "workspace":
            self.add("LEGACY_LOCATOR", path + "/locator", "Use line ranges for supplied snapshots.", item)
        if source is None and ref["kind"] == "local":
            return
        source_id = source.source_id if source else ref.get("source_id")
        if source_id is None:
            return
        version = source.version_id if source else ref["id"]
        reference = evidence.EvidenceReference(source_id, version, locator, row["quote"],
                                               quote_sha256=row.get("quote_sha256"))
        locus = (source_id, version, locator)
        if locus in self.loci:
            self.add("DUPLICATE_PASSAGE", path + "/locator", "Reuse the existing proposal evidence item.", item)
        self.loci.add(locus)
        self.references[item] = reference
        if locator.kind == "line_range" and (type(locator.start_line) is not int or
                                              type(locator.end_line) is not int or locator.start_line > locator.end_line):
            self.add("EVIDENCE_LOCATOR", path + "/locator", "End line must be at or after the start line.", item)
        elif source:
            result = evidence.resolve(reference, {(source_id, version): source})
            if result.status == "quotation_mismatch":
                self.add("EVIDENCE_QUOTE_MISMATCH", path + "/quote",
                         "Quote the exact inclusive lines with LF separators and check any quote hash.", item)
            elif result.status == "invalid_locator":
                self.add("EVIDENCE_LOCATOR", path + "/locator", "Choose valid lines within the snapshot.", item)
        elif reference.quote_sha256 and reference.quote_sha256 != evidence.fingerprint(reference.quote.encode("utf-8")):
            self.add("EVIDENCE_QUOTE_MISMATCH", path + "/quote_sha256", "Hash the supplied UTF-8 quote.", item)

    def entity_reference(self, ref, item, path):
        target = self.lookup(ref, "entities", item, path)
        if target:
            return target["entity_id"], target["type"]
        if ref["kind"] == "workspace" and "entity_type" in ref:
            return ref["id"], ref["entity_type"]
        return None

    def entity_revision(self, row, item, path):
        subject = self.entity_reference(row["entity"], item, path + "/entity")
        if subject and subject[1] != row["entity_type"]:
            self.add("ENTITY_TYPE_MISMATCH", path + "/entity_type", "Use the referenced entity's type.", item)
        attributes.validate_attributes(row["entity_type"], row.get("attributes", {}),
                                       applicability=row.get("applicability"))
        temporal.validate_lifecycle(row["entity_type"], row.get("lifecycle"))
        previous = row.get("previous")
        if previous:
            prior = self.lookup(previous, "entity_revisions", item, path + "/previous")
            if previous["kind"] == "local":
                self.previous[item] = previous["id"]
            if prior and prior["entity"] != row["entity"]:
                self.add("REVISION_IDENTITY", path + "/previous", "Revision must target the same entity.", item)
            if previous["kind"] == "workspace" and previous["id"] == row["revision_id"]:
                self.add("REVISION_CYCLE", path + "/previous", "An immutable revision cannot revise itself.", item)
        for key, value in row.get("attributes", {}).items():
            if value is None:
                continue
            attr_path = _pointer(path + "/attributes", key)
            if attributes.ENTITY_ATTRIBUTES[row["entity_type"]][key] == "reference":
                self.attribute_reference(value, "sources", item, attr_path)
            if isinstance(value, dict) and "kind" in value:
                self.scope_references(value.get("population"), item, attr_path + "/population")
                for field, category, expected in (("metric_ref", "entities", "metric"),
                                                   ("source_ref", "evidence_references", None)):
                    if value.get(field) is not None:
                        self.attribute_reference(value[field], category, item, _pointer(attr_path, field),
                                                 expected_types=(expected,) if expected else ())

    def attribute_reference(self, value, category, item, path, *, expected_types=()):
        prefix, _, identity = value.partition(":")
        if not identity or prefix not in ("local", "workspace") or not re.fullmatch(
            attributes.REFERENCE_PATTERN, identity
        ):
            self.add("INVALID_REFERENCE", path, "Use local:<item_id> or workspace:<immutable_id>.", item)
        elif prefix == "workspace":
            self.add("WORKSPACE_REFERENCE", path, "Verify identity, category and the enclosing product against the workspace.",
                     item, "workspace")
        else:
            target = self.lookup({"kind": "local", "id": identity}, category, item, path)
            if target and expected_types and target.get("type") not in expected_types:
                self.add("ENTITY_TYPE_MISMATCH", path, "Referenced entity has an incompatible type.", item)

    def scope_references(self, scope, item, path):
        if scope is None:
            return
        types = {"customer_segment": ("segment",), "user_segment": ("user_segment",),
                 "release": ("release",), "workflow": ("workflow",)}
        for clause in ("include", "exclude"):
            for axis, values in scope.get(clause, {}).items():
                if axis in types:
                    for i, value in enumerate(values):
                        self.attribute_reference(value, "entities", item, f"{path}/{clause}/{axis}/{i}",
                                                 expected_types=types[axis])

    def relation(self, row, item, path):
        left = self.entity_reference(row["subject"], item, path + "/subject")
        right = self.entity_reference(row["object"], item, path + "/object")
        if left and right:
            assessment = relationships.validate_relationship(
                row["predicate"], left, right, epistemic_status=row["epistemic_status"],
                scope=row.get("applicability"), evidence_refs=row["evidence"],
            )
            if assessment.classification == "requires_clarification":
                self.add("ENDPOINT_CLARIFICATION", path, assessment.reason, item, "warning")
        if row["predicate"] == "SUPERSEDES" and (row["epistemic_status"] != "source_explicit"
                                                  or row.get("effective") is None):
            self.add("SUPERSESSION_BASIS", path, "Provide an explicit assertion and effective interval.", item)

    def lineage(self, row, item, path, effective):
        self.evidence_links(row.get("basis", []), item, path + "/basis")
        for field in ("subject", "related"):
            self.lookup({"kind": "local", "id": row[field]}, "evidence_references", item, path + "/" + field)
        subject, related = self.references.get(row["subject"]), self.references.get(row["related"])
        if subject and related:
            basis = tuple(self.references[key] for key in row.get("basis", []) if key in self.references)
            evidence.EvidenceLineage(row["kind"], subject, related, basis, effective=effective,
                                     uncertainty=row.get("uncertainty"))

    def check_revision_cycles(self):
        visited = set()
        for item in self.previous:
            chain = set()
            node = item
            while node in self.previous and node not in visited:
                if node in chain:
                    self.add("REVISION_CYCLE", self.items[item][2] + "/previous",
                             "Remove the circular predecessor reference.", item)
                    break
                chain.add(node)
                node = self.previous[node]
            visited.update(chain)

    def run(self, fingerprint):
        self.register()
        if not any(self.document.get(key) for key in ("entities", "claims", "relations", "entity_revisions", "lineage")):
            self.add("EMPTY_PROPOSAL", "", "Supply at least one proposed knowledge or lineage item.")
        if not all(proposals._path(path, directory=True)
                   for path in self.document["scope"]["allowed_paths"]):
            self.add("SOURCE_SCOPE", "/scope/allowed_paths", "Use safe relative file or folder labels.")
        if sum(len(row["content"].encode("utf-8")) for row in self.document.get("sources", [])) > MAX_SOURCE_TOTAL:
            self.add("SOURCE_TOTAL_LIMIT", "/sources", "Supply at most 1,600,000 total source bytes.")
        if len(set(self.document["scope"]["allowed_paths"])) != len(self.document["scope"]["allowed_paths"]):
            self.add("SOURCE_SCOPE", "/scope/allowed_paths", "Remove duplicate path labels.")
        if "base_revision" in self.document:
            self.add("WORKSPACE_BASE_REVISION", "/base_revision", "Check the echoed workspace revision at preview.",
                     severity="workspace")
        for item, (category, row, path) in self.items.items():
            try:
                effective = _effective(row.get("effective"))
            except (ValueError, OverflowError):
                self.add("INVALID_TIME", path + "/effective", "Use valid same-precision bounds or a known event.", item)
                effective = None
            try:
                if "evidence" in row:
                    self.evidence_links(row["evidence"], item, path + "/evidence")
                attributes.validate_applicability(row.get("applicability"))
                self.scope_references(row.get("applicability"), item, path + "/applicability")
                if category == "sources":
                    self.source(row, item, path)
                elif category == "evidence_references":
                    self.passage(row, item, path)
                elif category == "entity_revisions":
                    self.entity_revision(row, item, path)
                elif category == "claims":
                    self.entity_reference(row["subject"], item, path + "/subject")
                elif category == "relations":
                    self.relation(row, item, path)
                elif category == "lineage":
                    self.lineage(row, item, path, effective)
            except (ValueError, OverflowError):
                self.add("INVALID_SEMANTICS", path, "Check canonical fields, endpoint roles, dates and evidence basis.", item)
        self.check_revision_cycles()
        return _result(self.diagnostics, {item: sorted(refs) for item, refs in self.dependencies.items()}, fingerprint)
