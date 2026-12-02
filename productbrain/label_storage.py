"""Migration 4 and transactional maintenance of derived terminology keys."""

from datetime import datetime, timezone

from .identity_labels import NORMALIZATION_VERSION, comparison_key

SCHEMA = """
CREATE TABLE entity_label_index_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    normalization_version TEXT NOT NULL
);
CREATE TABLE entity_revision_labels (
    product_id TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'entity' CHECK (category='entity'),
    identity_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    comparison_key TEXT NOT NULL,
    recorded_key TEXT NOT NULL,
    PRIMARY KEY (product_id, identity_id, revision_id),
    FOREIGN KEY (product_id,category,identity_id,revision_id)
        REFERENCES knowledge_revisions(product_id,category,identity_id,revision_id) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX entity_revision_label_seek ON entity_revision_labels
    (product_id, comparison_key, recorded_key, identity_id, revision_id);
CREATE TABLE entity_alias_assertions (
    product_id TEXT NOT NULL,
    alias_id TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'entity' CHECK (category='entity'),
    label TEXT NOT NULL CHECK (length(trim(label)) BETWEEN 1 AND 256),
    origin TEXT NOT NULL CHECK (origin IN ('source_explicit','reviewed_assertion')),
    evidence_id TEXT,
    reviewed_action_id TEXT NOT NULL CHECK (length(trim(reviewed_action_id))>0),
    recorded_at TEXT NOT NULL,
    effective_start TEXT,
    effective_end TEXT,
    effective_precision TEXT CHECK (effective_precision IN ('day','instant')),
    PRIMARY KEY (product_id,alias_id),
    FOREIGN KEY (product_id,category,identity_id)
        REFERENCES knowledge_identities(product_id,category,identity_id),
    FOREIGN KEY (product_id,evidence_id) REFERENCES knowledge_passages(product_id,evidence_id),
    CHECK (origin <> 'source_explicit' OR evidence_id IS NOT NULL),
    CHECK (product_id <> ''),
    CHECK (effective_precision IS NOT NULL OR (effective_start IS NULL AND effective_end IS NULL))
);
CREATE TABLE entity_alias_keys (
    product_id TEXT NOT NULL,
    alias_id TEXT NOT NULL,
    comparison_key TEXT NOT NULL,
    recorded_key TEXT NOT NULL,
    PRIMARY KEY (product_id,alias_id),
    FOREIGN KEY (product_id,alias_id)
        REFERENCES entity_alias_assertions(product_id,alias_id) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX entity_alias_key_seek ON entity_alias_keys
    (product_id,comparison_key,recorded_key,alias_id);
CREATE TABLE entity_label_pending (
    product_id TEXT NOT NULL,
    key_kind TEXT NOT NULL CHECK (key_kind IN ('revision','alias')),
    identity_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    PRIMARY KEY (product_id,key_kind,identity_id,item_id)
) WITHOUT ROWID;
CREATE TRIGGER entity_alias_append_only_update BEFORE UPDATE ON entity_alias_assertions
BEGIN
    SELECT RAISE(ABORT, 'Alias assertions are immutable');
END;
CREATE TRIGGER entity_alias_append_only_delete BEFORE DELETE ON entity_alias_assertions
BEGIN
    SELECT RAISE(ABORT, 'Alias assertions are immutable');
END;
CREATE TRIGGER entity_alias_append_only_replace BEFORE INSERT ON entity_alias_assertions
WHEN EXISTS (SELECT 1 FROM entity_alias_assertions
             WHERE product_id=NEW.product_id AND alias_id=NEW.alias_id)
BEGIN
    SELECT RAISE(ABORT, 'Alias assertions are immutable');
END;
CREATE TRIGGER entity_alias_mark_pending AFTER INSERT ON entity_alias_assertions
BEGIN
    INSERT OR IGNORE INTO entity_label_pending VALUES (NEW.product_id,'alias','',NEW.alias_id);
END;
""" + "".join(f"""
CREATE TRIGGER entity_label_mark_{event} AFTER {event} ON knowledge_revisions
BEGIN
    {''.join(f"INSERT OR IGNORE INTO entity_label_pending SELECT {row}.product_id,'revision',{row}.identity_id,{row}.revision_id WHERE {row}.category='entity';" for row in rows)}
END;
""" for event, rows in (("insert", ("NEW",)), ("update", ("OLD", "NEW")), ("delete", ("OLD",))))


def installed(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name='entity_label_index_state'").fetchone() is not None


def ready(db):
    return (db.execute("SELECT normalization_version FROM entity_label_index_state").fetchone()
            == (NORMALIZATION_VERSION,)
            and db.execute("SELECT 1 FROM entity_label_pending LIMIT 1").fetchone() is None)


def recorded_key(value):
    instant = datetime.fromisoformat(value) if isinstance(value, str) else value
    if instant.utcoffset() is None:
        raise ValueError("Recorded terminology requires a timezone")
    return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _derived(rows, *, strict=False):
    for *identity, label, recorded in rows:
        if label is None:
            continue
        try:
            key = comparison_key(label)
        except ValueError:
            if strict:
                raise
            # An unsupported legacy name cannot match an accepted query key.
            continue
        yield (*identity, key, recorded_key(recorded))


def sync(db, *, rebuild=False):
    """Repair the derived keys in a caller-owned write transaction."""
    if not db.in_transaction:
        raise ValueError("Label sync requires a write transaction")
    if not installed(db):
        return
    if rebuild:
        db.execute("DELETE FROM entity_revision_labels")
        db.execute("DELETE FROM entity_alias_keys")
        db.execute("DELETE FROM entity_label_pending")
        db.execute("""INSERT INTO entity_label_pending
                   SELECT product_id,'revision',identity_id,revision_id FROM knowledge_revisions
                   WHERE category='entity' AND json_extract(metadata,'$.name') IS NOT NULL""")
        db.execute("""INSERT INTO entity_label_pending
                   SELECT product_id,'alias','',alias_id FROM entity_alias_assertions""")
        db.execute("INSERT OR REPLACE INTO entity_label_index_state VALUES (1,?)", (NORMALIZATION_VERSION,))
    elif db.execute("SELECT normalization_version FROM entity_label_index_state").fetchone() != (NORMALIZATION_VERSION,):
        raise ValueError("Label normalization changed; run explicit migration with a fresh backup to rebuild keys")
    if db.execute("SELECT 1 FROM entity_label_pending LIMIT 1").fetchone() is None:
        return
    db.execute("""DELETE FROM entity_revision_labels WHERE (product_id,identity_id,revision_id) IN
                (SELECT product_id,identity_id,item_id FROM entity_label_pending WHERE key_kind='revision')""")
    db.executemany("""INSERT INTO entity_revision_labels
        (product_id,identity_id,revision_id,comparison_key,recorded_key) VALUES (?,?,?,?,?)""",
        _derived(db.execute("""
            SELECT r.product_id,r.identity_id,r.revision_id,json_extract(r.metadata,'$.name'),r.recorded_at
            FROM entity_label_pending AS p CROSS JOIN knowledge_revisions AS r
            WHERE p.key_kind='revision' AND r.product_id=p.product_id AND r.category='entity'
              AND r.identity_id=p.identity_id AND r.revision_id=p.item_id
        """)))
    db.executemany("INSERT INTO entity_alias_keys VALUES (?,?,?,?)", _derived(db.execute("""
        SELECT a.product_id,a.alias_id,a.label,a.recorded_at FROM entity_label_pending AS p
        CROSS JOIN entity_alias_assertions AS a
        WHERE p.key_kind='alias' AND a.product_id=p.product_id AND a.alias_id=p.item_id
    """), strict=True))
    db.execute("DELETE FROM entity_label_pending")
