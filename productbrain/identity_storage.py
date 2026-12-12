"""Additive authoritative identity decisions and receipts."""

SCHEMA = """
CREATE TABLE identity_review_actions (
    operation_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL CHECK (product_id <> ''),
    kind TEXT NOT NULL CHECK (kind IN ('add_alias','reconcile','withdraw_alias','withdraw_equivalence')),
    category TEXT NOT NULL DEFAULT 'entity' CHECK (category='entity'),
    identity_id TEXT NOT NULL,
    representative_id TEXT,
    alias_id TEXT,
    evidence_id TEXT,
    reverses TEXT,
    recorded_key TEXT NOT NULL,
    operation_sha256 TEXT NOT NULL CHECK (length(operation_sha256)=64),
    rationale TEXT NOT NULL CHECK (length(rationale) BETWEEN 1 AND 1200),
    workspace_id TEXT NOT NULL,
    incarnation TEXT NOT NULL,
    reviewed_generation INTEGER NOT NULL,
    committed_generation INTEGER NOT NULL CHECK (committed_generation=reviewed_generation+1),
    receipt_id TEXT NOT NULL UNIQUE,
    preview_id TEXT NOT NULL,
    UNIQUE (product_id,operation_id),
    UNIQUE (product_id,reverses),
    FOREIGN KEY (product_id) REFERENCES knowledge_products(product_id),
    FOREIGN KEY (product_id,category,identity_id) REFERENCES knowledge_identities(product_id,category,identity_id),
    FOREIGN KEY (product_id,category,representative_id) REFERENCES knowledge_identities(product_id,category,identity_id),
    FOREIGN KEY (product_id,alias_id) REFERENCES entity_alias_assertions(product_id,alias_id),
    FOREIGN KEY (product_id,evidence_id) REFERENCES knowledge_passages(product_id,evidence_id),
    FOREIGN KEY (product_id,reverses) REFERENCES identity_review_actions(product_id,operation_id),
    CHECK ((kind IN ('add_alias','withdraw_alias') AND alias_id IS NOT NULL AND representative_id IS NULL)
        OR (kind IN ('reconcile','withdraw_equivalence') AND alias_id IS NULL
            AND representative_id IS NOT NULL AND representative_id <> identity_id)),
    CHECK ((kind IN ('withdraw_alias','withdraw_equivalence')) = (reverses IS NOT NULL)),
    CHECK (reverses IS NULL OR reverses <> operation_id)
);
CREATE INDEX identity_review_member ON identity_review_actions
    (product_id,identity_id,recorded_key,operation_id) WHERE kind='reconcile';
CREATE INDEX identity_review_representative ON identity_review_actions
    (product_id,representative_id,recorded_key,operation_id) WHERE kind='reconcile';
CREATE TRIGGER identity_review_no_update BEFORE UPDATE ON identity_review_actions
BEGIN
    SELECT RAISE(ABORT,'Identity review is immutable');
END;
CREATE TRIGGER identity_review_no_delete BEFORE DELETE ON identity_review_actions
BEGIN
    SELECT RAISE(ABORT,'Identity review is immutable');
END;
CREATE TRIGGER identity_review_no_replace BEFORE INSERT ON identity_review_actions
WHEN EXISTS (SELECT 1 FROM identity_review_actions WHERE operation_id=NEW.operation_id
             OR receipt_id=NEW.receipt_id OR (product_id=NEW.product_id AND reverses=NEW.reverses))
BEGIN
    SELECT RAISE(ABORT,'Identity review is immutable');
END;
"""


def installed(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name='identity_review_actions'").fetchone() is not None
