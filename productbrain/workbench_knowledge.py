"""Bounded canonical reads for the loopback workbench."""

import json
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime

from . import entity_lookup, evidence, identity_resolution, identity_review, identity_storage, migrations, projection, temporal
from .vocabulary import ENTITIES


def read(store, operation, query):
    def get(key, default=None):
        return query.get(key, [default])[0]

    if operation == "workspace":
        with closing(migrations._open(store.path, "ro")) as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='knowledge_projection'").fetchone():
                ledger = db.execute("SELECT 1 FROM sqlite_schema WHERE name='schema_migrations'").fetchone()
                schema = db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] if ledger else 0
                return {"schema_version": schema or 0, "status": "migration_required", "products": []}
            schema = db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
            products = [r[0] for r in db.execute("SELECT product_id FROM knowledge_products ORDER BY product_id LIMIT 51")]
            return {**projection.state(db), "schema_version": schema, "products": products[:50],
                    "products_incomplete": len(products) > 50,
                    "entity_types": [{"id": entity.id, "label": entity.label} for entity in ENTITIES]}
    product = get("product")
    with entity_lookup.snapshot(store.path, product) as reader:
        effective = get("effective")
        recorded = get("recorded")
        cutoff = (datetime.fromisoformat(recorded) if len(recorded) > 10 else date.fromisoformat(recorded)) if recorded else None
        if operation == "resolve":
            view = temporal.View(product, date.fromisoformat(effective), cutoff or date.today(),
                                 {"state": "universal"}) if effective else None
            result = identity_resolution.resolve(reader, label=get("label"), identity_id=get("identity"),
                                                 entity_type=get("type"), view=view,
                                                 recorded_cutoff=None if view else cutoff)
            return {"status": result.status, "limits": result.limits, "candidates": [
                asdict(candidate) if hasattr(candidate, "__dataclass_fields__") else candidate._asdict()
                for candidate in result.candidates]}
        identity = get("identity")
        if operation == "history":
            if reader.identity(identity) is None:
                return None
            page = reader.history(identity, limit=5, after=get("after", ""))
            alias_rows = []
            if identity_storage.installed(reader._db):
                alias_rows = reader._db.execute("""
                    WITH sample AS MATERIALIZED (
                      SELECT product_id,alias_id,identity_id,label,origin,reviewed_action_id,recorded_at
                        FROM entity_alias_assertions WHERE product_id=? ORDER BY alias_id LIMIT 65
                    )
                    SELECT s.alias_id,s.identity_id,s.label,s.origin,s.recorded_at,r.operation_id
                    FROM sample AS s LEFT JOIN identity_review_actions AS r
                    ON r.product_id=s.product_id AND r.reverses=s.reviewed_action_id AND r.recorded_key<=?
                """, (product, identity_resolution._cutoff(cutoff))).fetchall()
            return {"alias_history": [dict(alias_id=row[0],label=row[2],origin=row[3],
                                           recorded_at=row[4],withdrawn_by=row[5])
                                      for row in alias_rows[:64] if row[1] == identity
                                      and identity_resolution._cutoff(datetime.fromisoformat(row[4]))
                                      <= identity_resolution._cutoff(cutoff)],
                    "aliases_incomplete": len(alias_rows)>64, "revisions": [asdict(row) for row in page.records], "next_cursor": page.next_cursor,
                    **identity_review.associations(reader, identity, recorded_cutoff=cutoff)}
        if operation == "revision":
            revision = reader.revision(identity, get("revision"))
            if revision is None:
                return None
            page = reader.evidence(identity, revision.revision_id, limit=10, after=get("after", ""))
            return {"revision": asdict(revision), "evidence": [row._asdict() for row in page.records],
                    "next_cursor": page.next_cursor}
        if operation == "source":
            version = entity_lookup._key(get("version"))
            row = reader._db.execute("""
                SELECT source_id,previous_version_id,recorded_at,content,content_sha256,metadata,legacy_version_id
                FROM knowledge_source_versions WHERE product_id=? AND version_id=?
            """, (product, version)).fetchone()
            if row is None:
                return None
            source, previous, timestamp, content, digest, metadata, legacy = row
            if legacy:
                stored = json.loads(reader._db.execute("SELECT payload FROM versions WHERE version_id=?", (legacy,)).fetchone()[0])
                text = stored.get("provenance", {}).get("snapshot", stored["text"])
            else:
                if evidence.fingerprint(content) != digest:
                    raise ValueError("Stored source fingerprint does not match")
                text = content.decode("utf-8")
            return {"version_id":version,"source_id":source,"previous_version_id":previous,
                    "recorded_at":timestamp,"text":text,"title":json.loads(metadata).get("title")}
        if operation == "passage":
            key = entity_lookup._key(get("evidence"))
            row = reader._db.execute("""
                SELECT p.version_id,p.span_id,p.start_line,p.end_line,p.quote,v.source_id,
                       v.recorded_at,v.previous_version_id,v.metadata,v.legacy_version_id
                FROM knowledge_passages AS p JOIN knowledge_source_versions AS v
                ON v.product_id=p.product_id AND v.version_id=p.version_id
                WHERE p.product_id=? AND p.evidence_id=?
            """, (product, key)).fetchone()
            if row is None:
                return None
            version, span, start, end, quote, source, recorded_at, previous, metadata, legacy = row
            if legacy:
                resolved = projection.resolve_legacy(reader._db, product, key)
                if resolved:
                    quote = resolved["quote"]
            relationships = reader._db.execute("""SELECT kind,subject_evidence_id,related_evidence_id
                FROM knowledge_evidence_lineage WHERE product_id=? ORDER BY lineage_id LIMIT 65""",
                (product,)).fetchall()
            return {"lineage": [{"kind": item[0], "subject": item[1], "related": item[2]}
                                for item in relationships[:64] if key in item[1:]],
                    "lineage_incomplete": len(relationships) > 64, "evidence_id": key, "version_id": version, "span_id": span, "start_line": start, "end_line": end,
                    "quote": quote, "source_id": source, "recorded_at": recorded_at, "previous_version_id": previous,
                    "title": json.loads(metadata).get("title"), "legacy": bool(legacy)}
    raise ValueError("Unknown canonical operation")
