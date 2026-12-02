"""Migration 2 and its internal, freshness-gated knowledge projection."""

import hashlib
import json
import sqlite3

from . import label_storage
from .vocabulary import ENTITIES, PREDICATES

# Compound keys keep references within a product partition of this one workspace.
# The empty partition is reserved for explicitly unclassified legacy content.
SCHEMA = """
CREATE TABLE knowledge_projection (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    workspace_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation >= 0),
    projected_generation INTEGER NOT NULL CHECK (projected_generation BETWEEN 0 AND generation)
);
CREATE TABLE knowledge_products (
    product_id TEXT PRIMARY KEY NOT NULL
);
CREATE TABLE knowledge_sources (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    source_id TEXT NOT NULL,
    PRIMARY KEY (product_id, source_id)
);
CREATE TABLE knowledge_source_versions (
    product_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    previous_version_id TEXT,
    legacy_version_id TEXT UNIQUE REFERENCES versions(version_id) ON DELETE CASCADE,
    content BLOB,
    content_sha256 TEXT,
    effective_at TEXT,
    effective_end TEXT,
    effective_precision TEXT CHECK (effective_precision IN ('day', 'instant')),
    recorded_at TEXT NOT NULL,
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, version_id),
    UNIQUE (product_id, source_id, version_id),
    FOREIGN KEY (product_id, source_id) REFERENCES knowledge_sources(product_id, source_id),
    FOREIGN KEY (product_id, source_id, previous_version_id)
        REFERENCES knowledge_source_versions(product_id, source_id, version_id),
    CHECK ((legacy_version_id IS NOT NULL AND legacy_version_id = version_id AND content IS NULL)
           OR (legacy_version_id IS NULL AND product_id <> '' AND content IS NOT NULL AND content_sha256 IS NOT NULL)),
    CHECK (previous_version_id IS NULL OR previous_version_id <> version_id)
);
CREATE TABLE knowledge_passages (
    product_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    start_line INTEGER,
    end_line INTEGER,
    quote TEXT,
    PRIMARY KEY (product_id, evidence_id),
    FOREIGN KEY (product_id, version_id)
        REFERENCES knowledge_source_versions(product_id, version_id) ON DELETE CASCADE,
    CHECK ((start_line IS NULL AND end_line IS NULL) OR
           (start_line IS NOT NULL AND end_line IS NOT NULL AND start_line >= 1 AND end_line >= start_line))
);
CREATE TABLE knowledge_identities (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    category TEXT NOT NULL CHECK (category IN ('entity', 'claim', 'relation')),
    identity_id TEXT NOT NULL,
    PRIMARY KEY (product_id, category, identity_id)
);
CREATE TABLE knowledge_revisions (
    product_id TEXT NOT NULL,
    category TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    previous_revision_id TEXT,
    legacy_version_id TEXT REFERENCES versions(version_id) ON DELETE CASCADE,
    entity_type TEXT,
    predicate TEXT,
    subject_id TEXT,
    object_id TEXT,
    endpoint_category TEXT GENERATED ALWAYS AS ('entity') VIRTUAL,
    effective_at TEXT,
    effective_end TEXT,
    effective_precision TEXT CHECK (effective_precision IN ('day', 'instant')),
    recorded_at TEXT NOT NULL,
    attributes TEXT CHECK (attributes IS NULL OR (json_valid(attributes) AND json_type(attributes) = 'object')),
    applicability TEXT CHECK (applicability IS NULL OR (json_valid(applicability) AND json_type(applicability) = 'object')),
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, category, identity_id, revision_id),
    FOREIGN KEY (product_id, category, identity_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    FOREIGN KEY (product_id, category, identity_id, previous_revision_id)
        REFERENCES knowledge_revisions(product_id, category, identity_id, revision_id),
    FOREIGN KEY (product_id, endpoint_category, subject_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    FOREIGN KEY (product_id, endpoint_category, object_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    CHECK (previous_revision_id IS NULL OR previous_revision_id <> revision_id),
    CHECK (legacy_version_id IS NOT NULL OR product_id <> ''),
    CHECK ((category = 'entity' AND subject_id IS NULL AND object_id IS NULL AND predicate IS NULL)
        OR (category = 'claim' AND subject_id IS NOT NULL AND object_id IS NULL AND predicate IS NULL)
        OR (category = 'relation' AND subject_id IS NOT NULL AND object_id IS NOT NULL AND predicate IS NOT NULL))
);
CREATE TABLE knowledge_revision_evidence (
    product_id TEXT NOT NULL,
    category TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (product_id, category, identity_id, revision_id, evidence_id),
    FOREIGN KEY (product_id, category, identity_id, revision_id)
        REFERENCES knowledge_revisions(product_id, category, identity_id, revision_id) ON DELETE CASCADE,
    FOREIGN KEY (product_id, evidence_id)
        REFERENCES knowledge_passages(product_id, evidence_id) ON DELETE CASCADE
);
CREATE TABLE knowledge_evidence_lineage (
    product_id TEXT NOT NULL,
    lineage_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('same_revision', 'revision', 'correction', 'repeated', 'derived', 'independent', 'unknown')),
    subject_evidence_id TEXT NOT NULL,
    related_evidence_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, lineage_id),
    FOREIGN KEY (product_id, subject_evidence_id) REFERENCES knowledge_passages(product_id, evidence_id),
    FOREIGN KEY (product_id, related_evidence_id) REFERENCES knowledge_passages(product_id, evidence_id)
);
CREATE TABLE knowledge_lineage_basis (
    product_id TEXT NOT NULL,
    lineage_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (product_id, lineage_id, evidence_id),
    FOREIGN KEY (product_id, lineage_id) REFERENCES knowledge_evidence_lineage(product_id, lineage_id),
    FOREIGN KEY (product_id, evidence_id) REFERENCES knowledge_passages(product_id, evidence_id)
);
CREATE TABLE knowledge_projection_limits (
    version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    PRIMARY KEY (version_id, code)
);
CREATE INDEX knowledge_passages_version ON knowledge_passages(product_id, version_id);
CREATE INDEX knowledge_revisions_legacy ON knowledge_revisions(legacy_version_id);
CREATE INDEX knowledge_revision_by_evidence ON knowledge_revision_evidence(product_id, evidence_id);
CREATE TABLE IF NOT EXISTS graph_proposal_jobs (
    proposal_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL
);
""" + "".join(
    f"""CREATE TRIGGER knowledge_dirty_{table}_{event.lower()} AFTER {event} ON {table}
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
"""
    for table in ("versions", "graph_proposal_jobs") for event in ("INSERT", "UPDATE", "DELETE")
)

ENTITY_TYPES = frozenset(entry.id for entry in ENTITIES)
PREDICATE_IDS = frozenset(entry.id for entry in PREDICATES)


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def _signature(value):
    return hashlib.sha256(_encoded(value).encode()).hexdigest()


def _limit(connection, version, code):
    connection.execute("INSERT OR IGNORE INTO knowledge_projection_limits VALUES (?, ?)", (version, code))


def _legacy_rows(connection):
    return connection.execute("SELECT version_id, source_id, recorded_at, payload FROM versions ORDER BY version_id")


def _legacy_metadata(payload):
    provenance = payload.get("provenance")
    return provenance if isinstance(provenance, dict) else {}


def _partition(metadata):
    product = metadata.get("product_id")
    # Only committed proposal provenance supplies product association. Imports
    # do not persist provenance and their IDs carry no authority.
    if (isinstance(product, str) and product and metadata.get("review_status") == "accepted"
            and metadata.get("category") in ("entities", "claims", "relations")):
        return product
    return ""


def _identity(connection, product, category, identity):
    connection.execute("INSERT OR IGNORE INTO knowledge_identities VALUES (?, ?, ?)",
                       (product, category, identity))


def _revision(connection, product, category, identity, revision_id, version, payload, recorded,
              metadata, *, entity_type=None, predicate=None, subject=None, object_=None):
    _identity(connection, product, category, identity)
    connection.execute("""
        INSERT INTO knowledge_revisions (
            product_id, category, identity_id, revision_id, legacy_version_id, entity_type,
            predicate, subject_id, object_id, effective_at, effective_precision, recorded_at, metadata
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (product, category, identity, revision_id, version, entity_type, predicate, subject,
              object_, payload["date"], "day" if payload["date"] else None, recorded, _encoded(metadata)))
    connection.execute("INSERT INTO knowledge_revision_evidence VALUES (?, ?, ?, ?, ?)",
                       (product, category, identity, revision_id, version + "#text"))


def _source(connection, product, version, source_id, recorded, payload, metadata):
    connection.execute("INSERT OR IGNORE INTO knowledge_products VALUES (?)", (product,))
    connection.execute("INSERT OR IGNORE INTO knowledge_sources VALUES (?, ?)", (product, source_id))
    connection.execute("""
        INSERT INTO knowledge_source_versions (
            product_id, source_id, version_id, legacy_version_id, content_sha256,
            effective_at, effective_precision, recorded_at, metadata
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (product, source_id, version, version, metadata.get("sha256"), payload["date"], "day" if payload["date"] else None, recorded,
              _encoded({"kind": payload["kind"], "synthetic": payload["synthetic"],
                        **{k: metadata[k] for k in ("relative_path", "source_effective_at",
                                                   "source_recorded_at") if k in metadata}})))
    start, end = metadata.get("start_line"), metadata.get("end_line")
    if not (type(start) is int and type(end) is int and 1 <= start <= end):
        if start is not None or end is not None:
            _limit(connection, version, "unclassified_locator")
        start = end = None
    connection.execute("""
        INSERT INTO knowledge_passages (product_id, evidence_id, version_id, span_id, start_line, end_line)
        VALUES (?, ?, ?, 'text', ?, ?)
        """, (product, version + "#text", version, start, end))


def _project(connection, version, source_id, recorded, payload):
    metadata = _legacy_metadata(payload)
    product = _partition(metadata)
    _source(connection, product, version, source_id, recorded, payload, metadata)
    if not product:
        _limit(connection, version, "unclassified_product")
    category = metadata.get("category")
    explicit_type = metadata.get("entity_type")
    labels = payload["entities"]
    for identity, label in sorted(labels.items()):
        known_type = explicit_type if category in ("entities", "claims") and explicit_type in ENTITY_TYPES else None
        _revision(connection, product, "entity", identity, version, version, payload, recorded,
                  {"name": label}, entity_type=known_type)
        if known_type is None:
            _limit(connection, version, "untyped_endpoint")
    if category == "claims" and isinstance(metadata.get("statement"), str):
        if len(labels) == 1:
            _revision(connection, product, "claim", source_id, version, version, payload, recorded,
                      {"statement": metadata["statement"], "legacy_item_id": metadata.get("item_id"),
                       "epistemic_status": metadata.get("epistemic_status")},
                      subject=next(iter(labels)))
        else:
            _limit(connection, version, "unresolved_claim_subject")
    edges = [(edge, "source asserted") for edge in payload["edges"]]
    if metadata.get("epistemic_status") == "inferred" and isinstance(metadata.get("relation"), dict):
        edges.append((metadata["relation"], "inferred"))
    seen = set()
    for edge, status in edges:
        if edge.get("from") not in labels or edge.get("to") not in labels or not isinstance(edge.get("type"), str):
            _limit(connection, version, "unresolved_relationship_endpoint")
            continue
        if edge["type"] not in PREDICATE_IDS:
            _limit(connection, version, "legacy_predicate")
        identity = _signature([edge["from"], edge["to"], edge["type"], status])
        if identity in seen:
            _limit(connection, version, "repeated_legacy_edge")
            continue
        seen.add(identity)
        _revision(connection, product, "relation", identity, version, version, payload, recorded,
                  {"legacy_graph_status": status, "legacy_item_id": metadata.get("item_id"),
                   "legacy_retrieval_edge_id": _signature([version, edge]) if status != "inferred" else None},
                  predicate=edge["type"], subject=edge["from"], object_=edge["to"])


def backfill(connection):
    """Project committed legacy rows once inside migration 2."""
    connection.execute("INSERT INTO knowledge_projection VALUES (1, lower(hex(randomblob(16))), 0, 0)")
    for version, source_id, recorded, raw in _legacy_rows(connection):
        try:
            payload = json.loads(raw)
            if _signature(payload) != version or payload["id"] != source_id:
                raise ValueError("Legacy version identity or payload fingerprint mismatch")
            provenance = _legacy_metadata(payload)
            if "snapshot" in provenance and hashlib.sha256(provenance["snapshot"].encode()).hexdigest() != provenance.get("sha256"):
                raise ValueError("Legacy source fingerprint mismatch")
            _project(connection, version, source_id, recorded, payload)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("Legacy record cannot be safely projected; no records changed") from error
    verify_backfill(connection)


def verify_backfill(connection):
    missing = connection.execute("""
        SELECT 1 FROM versions AS v
        LEFT JOIN knowledge_source_versions AS k ON k.legacy_version_id = v.version_id
        LEFT JOIN knowledge_passages AS p ON p.product_id = k.product_id
            AND p.version_id = k.version_id AND p.evidence_id = v.version_id || '#text'
        WHERE k.version_id IS NULL OR p.evidence_id IS NULL OR p.span_id <> 'text'
           OR v.source_id <> k.source_id OR v.recorded_at <> k.recorded_at
           OR k.effective_at IS NOT json_extract(v.payload, '$.date')
           OR k.content_sha256 IS NOT json_extract(v.payload, '$.provenance.sha256')
        LIMIT 1
    """).fetchone()
    orphan = connection.execute("""
        SELECT 1 FROM knowledge_revisions AS r
        LEFT JOIN knowledge_revision_evidence AS e
            ON e.product_id = r.product_id AND e.category = r.category
            AND e.identity_id = r.identity_id AND e.revision_id = r.revision_id
            AND e.evidence_id = r.legacy_version_id || '#text'
        WHERE r.legacy_version_id IS NOT NULL AND e.evidence_id IS NULL
        LIMIT 1
    """).fetchone()
    if missing or orphan:
        raise ValueError("Projection verification failed: missing or mismatched legacy evidence")


def state(connection):
    """Read generation under the caller's SQL snapshot."""
    row = connection.execute("SELECT workspace_id, generation, projected_generation FROM knowledge_projection"
                             " WHERE singleton = 1").fetchone()
    if row is None:
        raise ValueError("Knowledge projection is incomplete")
    workspace, generation, projected = row
    labels_current = not label_storage.installed(connection) or label_storage.ready(connection)
    return {"workspace_id": workspace, "generation": generation, "projected_generation": projected,
            "status": "current" if generation == projected and labels_current else "stale"}


def resolve_legacy(connection, product, evidence_id):
    """Resolve a compatibility passage in the same snapshot as its freshness test."""
    if not connection.in_transaction:
        raise ValueError("Projection lookup requires a caller-owned read transaction")
    if state(connection)["status"] != "current":
        raise ValueError("Knowledge projection is stale")
    row = connection.execute("""
        SELECT v.payload, p.span_id, p.start_line, p.end_line, k.content_sha256, v.version_id
        FROM knowledge_passages AS p JOIN knowledge_source_versions AS k USING(product_id, version_id)
        JOIN versions AS v ON v.version_id = k.legacy_version_id
        WHERE p.product_id = ? AND p.evidence_id = ?
    """, (product, evidence_id)).fetchone()
    if row is None:
        return None
    raw, span, start, end, digest, version = row
    payload = json.loads(raw)
    return {"version_id": version, "source_id": payload["id"], "span_id": span,
            "quote": payload["text"], "start_line": start, "end_line": end, "sha256": digest}
