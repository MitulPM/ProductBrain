"""Validate agent snapshots and apply approved graph items in one transaction."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import PurePosixPath

from . import review_storage
from . import store as storage
from .vocabulary import ENTITIES, PREDICATES

RELATION_TYPES = frozenset(predicate.id for predicate in PREDICATES)
ENTITY_TYPES = frozenset(entity.id for entity in ENTITIES)
SOURCE_TYPES = frozenset("""
decision decision_record research interview strategy observation release release_note requirements
experiment metric metrics roadmap product_spec note feedback report document markdown plain_text
""".split())
ITEM_FIELDS = {
    "entities": {"id", "type", "name", "evidence"},
    "claims": {"id", "subject_entity_id", "statement", "evidence", "epistemic_status"},
    "relations": {"id", "from_entity_id", "to_entity_id", "type", "evidence", "epistemic_status"},
}
ITEM_OPTIONAL = {
    "entities": {"description", "review_status"},
    "claims": {"effective_at", "recorded_at"},
    "relations": {"effective_at"},
}
STATUSES = {
    "entities": {"agent_proposed", "source_explicit"},
    "claims": {"source_reported", "inference", "hypothesis"},
    "relations": {"source_explicit", "inferred"},
}
REQUIRED = {"schema_version", "proposal_id", "product_id", "scope", "sources", *ITEM_FIELDS}
SOURCE_REQUIRED = {"id", "relative_path", "sha256", "source_kind", "content"}
SOURCE_OPTIONAL = {"title", "effective_at", "recorded_at", "synthetic"}
PROTECTED = {"node_modules", "vendor", "dist", "build", "__pycache__", "secrets", "credentials"}


def _shape(value, required, optional=()):
    return isinstance(value, dict) and required <= value.keys() <= required | set(optional)


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", value)


def _string(value, maximum):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def _utf8(value):
    try:
        return value.encode("utf-8")
    except UnicodeError:
        return None


def _digest(value):
    return hashlib.sha256(value).hexdigest()


def _path(value, directory=False):
    if not _string(value, 300) or "\\" in value or any(ord(char) < 32 for char in value):
        return False
    parts = value.removesuffix("/").split("/") if directory else value.split("/")
    return all(part and not part.startswith(".") and ":" not in part
               and part.lower() not in PROTECTED for part in parts)


def _date(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Use an ISO date or timezone-qualified timestamp.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value).isoformat()
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Use an ISO date or timezone-qualified timestamp.")
    return parsed.astimezone(timezone.utc).date().isoformat()


def _result(errors):
    return {"schema_version": "1.0", "status": "error" if errors else "ok", "errors": errors}


def validate(bundle):
    """Check portable snapshots without treating scope labels as filesystem paths."""
    errors = []

    def add(item, message):
        errors.append({"item": item, "message": message})

    if not _shape(bundle, REQUIRED):
        add("proposal", "Expected the version 1.0 graph proposal fields.")
        return _result(errors)
    if bundle["schema_version"] != "1.0":
        add("schema_version", "Expected version 1.0.")
    for field in ("proposal_id", "product_id"):
        if not _identifier(bundle[field]):
            add(field, "Use a stable identifier of at most 96 characters.")
    scope = bundle["scope"]
    paths = scope.get("allowed_paths", []) if isinstance(scope, dict) else []
    if (not _shape(scope, {"root_label", "allowed_paths"})
            or not _string(scope["root_label"], 160) or not isinstance(paths, list)
            or not 1 <= len(paths) <= 100 or not all(_path(path, directory=True) for path in paths)):
        add("scope", "Supply a label and explicit relative file or folder paths.")
        paths = []
    inventory = {}
    identities = set()
    source_paths = set()
    if not isinstance(bundle["sources"], list) or not 1 <= len(bundle["sources"]) <= 100:
        add("sources", "Supply 1 to 100 source snapshots.")
    else:
        for index, item in enumerate(bundle["sources"]):
            key = f"sources[{index}]"
            if not _shape(item, SOURCE_REQUIRED, SOURCE_OPTIONAL) or not _identifier(item["id"]):
                add(key, "Invalid source fields or identifier.")
                continue
            source_id = item["id"]
            if source_id in identities:
                add(key, f"Duplicate identifier {source_id}.")
            identities.add(source_id)
            path = item["relative_path"]
            if not _path(path) or not any(path == allowed or (
                allowed.endswith("/") and path.startswith(allowed)
            ) for allowed in paths):
                add(key, "Source path falls outside the declared scope.")
            elif path in source_paths:
                add(key, "Duplicate source path.")
            else:
                source_paths.add(path)
                if PurePosixPath(path).suffix.lower() not in {".md", ".txt", ".markdown"}:
                    add(key, "Use a Markdown or plain-text snapshot.")
            content = item["content"]
            encoded = _utf8(content) if _string(content, 80_000) else None
            if not encoded or item["sha256"] != _digest(encoded):
                add(key, "Snapshot UTF-8 content must match its SHA-256.")
            else:
                inventory[source_id] = content.splitlines()
            if not isinstance(item["source_kind"], str) or item["source_kind"] not in SOURCE_TYPES:
                add(key, "Unsupported source kind.")
            if "title" in item and not _string(item["title"], 160):
                add(key, "Invalid source title.")
            if type(item.get("synthetic", False)) is not bool:
                add(key, "Synthetic must be a boolean.")
            try:
                _date(item.get("effective_at"))
                _date(item.get("recorded_at"))
            except (ValueError, OverflowError):
                add(key, "Invalid effective or recorded date.")
    entities = {}
    for category, fields in ITEM_FIELDS.items():
        if not isinstance(bundle[category], list) or len(bundle[category]) > 100:
            add(category, "Expected at most 100 items.")
            continue
        for index, item in enumerate(bundle[category]):
            key = f"{category}[{index}]"
            if not _shape(item, fields, ITEM_OPTIONAL[category]) or not _identifier(item["id"]):
                add(key, "Invalid item fields or identifier.")
                continue
            item_id = item["id"]
            if item_id in identities:
                add(key, f"Duplicate identifier {item_id}.")
            identities.add(item_id)
            status = item.get("review_status", "agent_proposed") if category == "entities" else item["epistemic_status"]
            if not isinstance(status, str) or status not in STATUSES[category]:
                add(key, "Unsupported status. Agent submissions cannot declare human verification.")
            if category == "entities":
                entities[item_id] = item
                if not isinstance(item["type"], str) or item["type"] not in ENTITY_TYPES:
                    add(key, "Unsupported entity type.")
                if not _string(item["name"], 160):
                    add(key, "Invalid entity name.")
                if "description" in item and not _string(item["description"], 1200):
                    add(key, "Invalid entity description.")
            elif category == "claims":
                if not _identifier(item["subject_entity_id"]) or item["subject_entity_id"] not in entities:
                    add(key, "Unknown subject entity.")
                if not _string(item["statement"], 1200):
                    add(key, "Invalid claim statement.")
            else:
                ends = item["from_entity_id"], item["to_entity_id"]
                if any(not _identifier(end) or end not in entities for end in ends):
                    add(key, "Unknown relationship endpoint.")
                elif ends[0] == ends[1]:
                    add(key, "Relationship endpoints must differ.")
                if not isinstance(item["type"], str) or item["type"] not in RELATION_TYPES:
                    add(key, "Unsupported relationship type.")
                if item["type"] == "SUPERSEDES" and (status != "source_explicit" or item.get("effective_at") is None):
                    add(key, "Supersession requires explicit evidence and an effective date.")
            try:
                _date(item.get("effective_at"))
                _date(item.get("recorded_at"))
            except (ValueError, OverflowError):
                add(key, "Invalid effective or recorded date.")
            _check_evidence(item["evidence"], inventory, key, add)
    if all(isinstance(bundle[category], list) and not bundle[category] for category in ITEM_FIELDS):
        add("items", "Supply at least one graph item.")
    if not errors:
        errors.extend(_chronology_errors(bundle))
    return _result(errors)


def _check_evidence(evidence, inventory, key, add):
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 5:
        add(key, "Each item requires 1 to 5 evidence spans.")
        return
    seen = set()
    for span in evidence:
        if not _shape(span, {"source_id", "start_line", "end_line", "quote"}):
            add(key, "Invalid evidence span fields.")
            continue
        source_id, start, end, quote = (span[field] for field in ("source_id", "start_line", "end_line", "quote"))
        lines = inventory.get(source_id) if isinstance(source_id, str) else None
        if (lines is None or type(start) is not int or type(end) is not int
                or not 1 <= start <= end <= len(lines)
                or not _string(quote, 1200) or quote != "\n".join(lines[start - 1:end])):
            add(key, "Evidence lines or quote do not match the supplied snapshot.")
        elif (source_id, start, end) in seen:
            add(key, "Duplicate evidence span.")
        else:
            seen.add((source_id, start, end))


def _entity_dates(bundle):
    source_dates = {row["id"]: _date(row.get("effective_at")) for row in bundle["sources"]}
    dates = {}
    for entity in bundle["entities"]:
        known = [source_dates[span["source_id"]] for span in entity["evidence"]
                 if source_dates[span["source_id"]]]
        dates[entity["id"]] = min(known) if known else None
    return dates


def _chronology_errors(bundle):
    dates = _entity_dates(bundle)
    kinds = {item["id"]: item["type"] for item in bundle["entities"]}
    errors = []
    source_dates = {row["id"]: _date(row.get("effective_at")) for row in bundle["sources"]}
    for relation in bundle["relations"]:
        successor, predecessor = relation["from_entity_id"], relation["to_entity_id"]
        effective = _date(relation.get("effective_at"))
        known = [dates[successor], dates[predecessor], *(
            source_dates[span["source_id"]] for span in relation["evidence"]
        )]
        if effective and any(value and value > effective for value in known):
            errors.append({"item": relation["id"], "message": "Relationship predates an endpoint or supporting evidence."})
        if relation["type"] != "SUPERSEDES":
            continue
        if (kinds[successor] != "decision" or kinds[predecessor] != "decision"
                or not dates[successor] or not dates[predecessor]
                or not dates[predecessor] < dates[successor] <= _date(relation["effective_at"])):
            errors.append({"item": relation["id"], "message": "Supersession must link an earlier dated decision to a newer one."})
    return errors


def _namespace(product_id, entity_id):
    return f"{product_id[:32]}:{_digest(product_id.encode())[:12]}:{entity_id}"


def _records(bundle, ids):
    sources = {source["id"]: source for source in bundle["sources"]}
    entities = {entity["id"]: entity for entity in bundle["entities"]}
    result = []
    for category in ITEM_FIELDS:
        for item in bundle[category]:
            item_id = item["id"]
            if item_id not in ids:
                continue
            status = item.get("review_status", "agent_proposed") if category == "entities" else item["epistemic_status"]
            if category == "entities":
                endpoints = [item_id]
            elif category == "claims":
                endpoints = [item["subject_entity_id"]]
            else:
                endpoints = [item["from_entity_id"], item["to_entity_id"]]
            canonical = {entity_id: _namespace(bundle["product_id"], entity_id) for entity_id in endpoints}
            labels = {canonical[entity_id]: entities[entity_id]["name"] for entity_id in endpoints}
            for index, span in enumerate(item["evidence"]):
                source = sources[span["source_id"]]
                path = source["relative_path"]
                identity = json.dumps([bundle["product_id"], path, category, item_id, index])
                metadata = {
                    "relative_path": path, "sha256": source["sha256"], "snapshot": source["content"],
                    "start_line": span["start_line"], "end_line": span["end_line"], "item_id": item_id,
                    "epistemic_status": status, "review_status": "accepted", "category": category,
                    "product_id": bundle["product_id"], "source_effective_at": source.get("effective_at"),
                    "source_recorded_at": source.get("recorded_at"),
                    "item_effective_at": item.get("effective_at"), "item_recorded_at": item.get("recorded_at"),
                }
                edges = []
                if category == "entities":
                    metadata["entity_type"] = item["type"]
                elif category == "claims":
                    metadata["statement"] = item["statement"]
                    metadata["entity_type"] = entities[endpoints[0]]["type"]
                else:
                    edge = {"from": canonical[endpoints[0]], "to": canonical[endpoints[1]], "type": item["type"]}
                    metadata["relation"] = edge
                    if status == "source_explicit":
                        edges = [edge]
                source_kind = source["source_kind"]
                result.append({
                    "id": "agent-span:" + _digest(identity.encode()),
                    "title": source.get("title") or PurePosixPath(path).name[:160],
                    "kind": "decision" if source_kind == "decision_record" else source_kind,
                    "synthetic": source.get("synthetic", False),
                    "date": max(filter(None, (_date(item.get("effective_at")),
                                              _date(source.get("effective_at")))), default=None),
                    "text": span["quote"], "entities": labels, "edges": edges, "provenance": metadata,
                })
    return result


def _groups(bundle):
    return [(category, item) for category in ITEM_FIELDS for item in bundle[category]]


def _type_conflicts(bundle, records):
    proposed = {_namespace(bundle["product_id"], item["id"]): item for item in bundle["entities"]}
    conflicts = {}
    for row in records:
        provenance = row.get("provenance", {})
        existing_type = provenance.get("entity_type")
        if not existing_type:
            continue
        for entity_id in row["entities"]:
            item = proposed.get(entity_id)
            if item and item["type"] != existing_type:
                conflicts[item["id"]] = {"item": item["id"],
                    "message": "An existing entity with this ID has a different type."}
    return list(conflicts.values())


def preview(store, bundle):
    result = validate(bundle)
    if result["errors"]:
        return result
    groups = _groups(bundle)
    rows = store.history()
    if conflicts := _type_conflicts(bundle, rows):
        return _result(conflicts)
    current = {row["id"]: row for row in rows}
    known_labels = {}
    for row in current.values():
        for entity, label in row["entities"].items():
            known_labels.setdefault(label.casefold(), set()).add(entity)
    sources = {row["id"]: row for row in bundle["sources"]}
    changes = {}
    for record in _records(bundle, {item["id"] for _, item in groups}):
        existing = current.get(record["id"])
        change = "new"
        if existing is not None:
            change = "reuse" if all(existing.get(key) == value for key, value in record.items()) else "update"
        changes.setdefault(record["provenance"]["item_id"], set()).add(change)
    items = []
    warnings = []
    for category, item in groups:
        item_id = item["id"]
        label = item.get("name") or item.get("statement") or (
            f"{item['from_entity_id']} → {item['to_entity_id']} · {item['type']}"
        )
        status = item.get("epistemic_status") or item.get("review_status", "agent_proposed")
        if category == "entities":
            canonical_id = _namespace(bundle["product_id"], item_id)
            if known_labels.get(label.casefold(), set()) - {canonical_id}:
                warnings.append(f"Multiple entities share the label {label}. Identities will remain separate.")
        if category == "relations":
            if item["type"] == "CONTRADICTS":
                warnings.append(f"{item_id} identifies a conflict. Both positions will be retained.")
            elif item["type"] == "SUPERSEDES":
                warnings.append(f"{item_id} supersedes a dated decision. Earlier evidence will be retained.")
            if status == "inferred":
                warnings.append(f"{item_id} is inferred. Approval preserves it for inspection as an inference.")
        item_changes = changes[item_id]
        items.append({
            "id": item_id, "category": category, "label": label, "status": status,
            "depends_on": [item[field] for field in ("subject_entity_id", "from_entity_id", "to_entity_id")
                           if field in item],
            "change": "update" if "update" in item_changes else "new" if "new" in item_changes else "reuse",
            "evidence": [{**span, "relative_path": sources[span["source_id"]]["relative_path"],
                          "sha256": sources[span["source_id"]]["sha256"]} for span in item["evidence"]],
        })
    return {**result, "proposal_id": bundle["proposal_id"], "items": items, "warnings": warnings,
            "counts": {category: len(bundle[category]) for category in ("sources", *ITEM_FIELDS)}}


def _init_ledger(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS graph_proposal_jobs (
            proposal_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL
        )
    """)


def review(store, bundle, accepted_ids=None, *, rejected_ids=None):
    """Commit a selected set and its ledger receipt or roll back both."""
    result = validate(bundle)
    if result["errors"]:
        return result
    groups = _groups(bundle)
    known = {item["id"] for _, item in groups}
    if accepted_ids is not None and (not isinstance(accepted_ids, list)
            or any(not isinstance(value, str) or value not in known for value in accepted_ids)
            or len(accepted_ids) != len(set(accepted_ids))):
        return _result([{"item": "accepted_ids", "message": "Use distinct item identifiers from this proposal."}])
    selected = known if accepted_ids is None else set(accepted_ids)
    if rejected_ids is not None and (not isinstance(rejected_ids, list)
            or any(not isinstance(value, str) or value not in known - selected for value in rejected_ids)
            or len(rejected_ids) != len(set(rejected_ids))):
        return _result([{"item": "rejected_ids", "message": "Reject only distinct, unaccepted items from this proposal."}])
    rejected = sorted(rejected_ids or [])
    if not selected:
        return _result([{"item": "accepted_ids", "message": "Select at least one item to apply."}])
    errors = []
    for _, item in groups:
        if item["id"] in selected and any(
            item[field] not in selected for field in ("subject_entity_id", "from_entity_id", "to_entity_id")
            if field in item
        ):
            errors.append({"item": item["id"], "message": "Accept the dependent entities before applying this item."})
    if errors:
        return _result(errors)
    proposal_id = bundle["proposal_id"]
    accepted = sorted(selected)
    reviewed = [bundle, accepted, rejected] if rejected else [bundle, accepted]
    digest = _digest(json.dumps(reviewed, sort_keys=True, ensure_ascii=True).encode())
    with closing(sqlite3.connect(store.path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _init_ledger(connection)
        if review_storage.installed(connection) and connection.execute(
            "SELECT 1 FROM native_proposal_receipts WHERE proposal_id=?", (proposal_id,)
        ).fetchone():
            return _result([{"item": proposal_id, "message": "This proposal ID already has a native review."}])
        existing = connection.execute(
            "SELECT digest, receipt FROM graph_proposal_jobs WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if existing:
            if existing[0] != digest:
                return _result([{"item": proposal_id, "message": "This proposal ID already records a different review. Use a new ID for a correction."}])
            receipt = json.loads(existing[1])
            return {**receipt, "status": "duplicate", "imported": 0,
                    "duplicates": receipt["imported"] + receipt["duplicates"]}
        records = (json.loads(payload) for (payload,) in connection.execute("SELECT payload FROM versions"))
        if conflicts := _type_conflicts(bundle, records):
            return _result(conflicts)
        if review_storage.installed(connection):
            for entity in bundle["entities"]:
                if entity["id"] not in selected:
                    continue
                identity = _namespace(bundle["product_id"], entity["id"])
                if connection.execute("""
                    SELECT 1 FROM knowledge_revisions WHERE product_id=? AND category='entity'
                    AND identity_id=? GROUP BY identity_id
                    HAVING count(legacy_version_id)=0
                """, (bundle["product_id"], identity)).fetchone():
                    return _result([{"item": entity["id"], "message": "Identity is owned by native v2 knowledge."}])
        writes = storage.write_records(connection, _records(bundle, selected))
        if writes["errors"]:
            connection.rollback()
            return _result([{"item": proposal_id, "message": "Could not apply the reviewed records. No changes were written."}])
        receipt = {**result, **writes, "proposal_id": proposal_id, "accepted_ids": accepted,
                   "skipped_ids": sorted(known - selected), "rejected_ids": rejected,
                   "deferred_ids": sorted(known - selected - set(rejected)),
                   "applied_at": datetime.now(timezone.utc).isoformat()}
        connection.execute("INSERT INTO graph_proposal_jobs VALUES (?, ?, ?)",
                           (proposal_id, digest, json.dumps(receipt)))
    return receipt


def jobs(store):
    with closing(sqlite3.connect(store.path)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'graph_proposal_jobs'"
        ).fetchone()
        if not exists:
            return []
        return [json.loads(row[0]) for row in connection.execute(
            "SELECT receipt FROM graph_proposal_jobs ORDER BY rowid DESC"
        )]
