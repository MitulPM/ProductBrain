"""Authoritative native writes and append-only legacy projection refresh."""

import hashlib
import json

from . import identity_storage, label_storage, projection

SCHEMA = """
ALTER TABLE knowledge_projection ADD COLUMN incarnation TEXT NOT NULL DEFAULT '';
UPDATE knowledge_projection SET incarnation = lower(hex(randomblob(16)));
CREATE TABLE native_proposal_receipts (
    proposal_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    digest TEXT NOT NULL,
    receipt TEXT NOT NULL CHECK (json_valid(receipt))
);
CREATE TABLE native_legacy_dependencies (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    PRIMARY KEY (product_id, version_id)
);
CREATE TRIGGER native_preserve_version BEFORE DELETE ON versions
WHEN EXISTS (SELECT 1 FROM native_legacy_dependencies WHERE version_id = OLD.version_id)
BEGIN
    SELECT RAISE(ABORT, 'Version is required by accepted native knowledge');
END;
CREATE TRIGGER native_preserve_version_update BEFORE UPDATE ON versions
WHEN EXISTS (SELECT 1 FROM native_legacy_dependencies WHERE version_id = OLD.version_id)
BEGIN
    SELECT RAISE(ABORT, 'Version is required by accepted native knowledge');
END;
CREATE TRIGGER native_receipt_no_replace BEFORE INSERT ON native_proposal_receipts
WHEN EXISTS (SELECT 1 FROM native_proposal_receipts WHERE proposal_id = NEW.proposal_id)
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
CREATE TRIGGER native_receipt_separate BEFORE INSERT ON graph_proposal_jobs
WHEN EXISTS (SELECT 1 FROM native_proposal_receipts WHERE proposal_id = NEW.proposal_id)
BEGIN
    SELECT RAISE(ABORT, 'Proposal identity belongs to an accepted native review');
END;
CREATE TRIGGER native_receipt_no_update BEFORE UPDATE ON native_proposal_receipts
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
CREATE TRIGGER native_receipt_no_delete BEFORE DELETE ON native_proposal_receipts
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
"""


def installed(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_proposal_receipts'").fetchone() is not None


def reset_guard(db):
    if identity_storage.installed(db) and db.execute("SELECT 1 FROM identity_review_actions LIMIT 1").fetchone():
        raise ValueError("Reset refused: this workspace contains accepted identity decisions.")
    if (label_storage.installed(db) and db.execute("SELECT 1 FROM entity_alias_assertions LIMIT 1").fetchone()
            or installed(db) and any(db.execute(query).fetchone() for query in (
        "SELECT 1 FROM native_proposal_receipts LIMIT 1",
        "SELECT 1 FROM knowledge_revisions WHERE legacy_version_id IS NULL LIMIT 1",
        "SELECT 1 FROM knowledge_source_versions WHERE legacy_version_id IS NULL LIMIT 1",
        "SELECT 1 FROM knowledge_evidence_lineage LIMIT 1",
    ))):
        raise ValueError("Reset refused: this workspace contains accepted v2 knowledge. Use a separate workspace or restore a backup to a new path.")


def authority(db):
    if not installed(db):
        raise ValueError("Run the explicit migration with a backup before reviewing v2 proposals")
    return db.execute("SELECT workspace_id, incarnation, generation FROM knowledge_projection").fetchone()


def refresh(db):
    """Refresh only missing legacy versions. Native rows are authoritative."""
    if not db.in_transaction:
        raise ValueError("Refresh requires a caller-owned write transaction")
    state = projection.state(db)
    if state["generation"] == state["projected_generation"]:
        label_storage.sync(db)
        return
    for version, source, recorded, raw in db.execute("""
        SELECT v.version_id, v.source_id, v.recorded_at, v.payload FROM versions AS v
        WHERE NOT EXISTS (SELECT 1 FROM knowledge_source_versions AS k WHERE k.legacy_version_id = v.version_id)
        ORDER BY v.version_id
    """):
        payload = json.loads(raw)
        if projection._signature(payload) != version or payload["id"] != source:
            raise ValueError("Legacy fingerprint mismatch during projection refresh")
        provenance = projection._legacy_metadata(payload)
        if "snapshot" in provenance and hashlib.sha256(provenance["snapshot"].encode()).hexdigest() != provenance.get("sha256"):
            raise ValueError("Legacy source fingerprint mismatch during projection refresh")
        projection._project(db, version, source, recorded, payload)
    projection.verify_backfill(db)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Projection foreign-key verification failed")
    label_storage.sync(db)
    db.execute("UPDATE knowledge_projection SET projected_generation=generation")


def pin(db, product, versions):
    db.executemany("INSERT OR IGNORE INTO native_legacy_dependencies VALUES (?,?)",
                   ((product, version) for version in versions if version is not None))
