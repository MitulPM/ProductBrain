"""Workspace-aware v2 review. Preview authority lives in one local review session."""

import json
import secrets
import time
from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import evidence, label_storage, migrations, projection, proposal_v2, review_storage

PREVIEW_SECONDS = 900


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def _load(raw):
    result = proposal_v2.validate(raw)
    if result["status"] not in ("valid", "requires_workspace_verification"):
        raise ValueError("Invalid v2 proposal: " + _json(result.get("diagnostics", [])))
    return json.loads(raw), result


def _selection(items, accepted, rejected):
    for values in (accepted, rejected):
        if (not isinstance(values, list) or any(not isinstance(i, str) or i not in items for i in values)
                or len(values) != len(set(values))):
            raise ValueError("Use distinct reviewed item IDs")
    if not accepted or set(accepted) & set(rejected):
        raise ValueError("Select at least one item and keep accepted and rejected IDs disjoint")
    return sorted(accepted), sorted(rejected)


def _receipt(db, doc, digest, accepted, rejected):
    row = db.execute("SELECT digest, receipt FROM native_proposal_receipts WHERE proposal_id=?",
                     (doc["proposal_id"],)).fetchone()
    if row is None:
        return None
    raw_digest, payload = row
    receipt = json.loads(payload)
    if (digest != raw_digest or receipt["accepted_ids"] != accepted or receipt["rejected_ids"] != rejected
            or receipt["product_id"] != doc["product_id"] or receipt["workspace_id"] != review_storage.authority(db)[0]):
        raise ValueError("Proposal identity already has a different committed review")
    return receipt


@dataclass(frozen=True)
class _Preview:
    digest: str
    authority: tuple
    path: Path
    create_product: bool
    expires: float


class ReviewSession:
    """Process-local, expiring preview authority, bound to an exact file and workspace."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        self.previews = {}

    def _connection(self):
        return closing(migrations._open(self.path, "rw"))

    def preview(self, raw, *, create_product=False):
        doc, report = _load(raw)
        with self._connection() as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            authority = review_storage.authority(db)
            if db.execute("SELECT 1 FROM native_proposal_receipts WHERE proposal_id=?",
                          (doc["proposal_id"],)).fetchone():
                raise ValueError("Proposal already committed; use exact receipt replay")
            review_storage.refresh(db)
            plan = _Plan(db, doc, create_product=create_product)
            plan.check(authority[2])
            token = secrets.token_urlsafe(32)
        self.previews.clear()
        self.previews[token] = _Preview(report["content_sha256"], authority, self.path, create_product,
                                        time.monotonic() + PREVIEW_SECONDS)
        return {"preview_id": token, "proposal_id": doc["proposal_id"], "schema_version": "2.0",
                "product_id": doc["product_id"], "workspace_id": authority[0],
                "incarnation": authority[1], "generation": authority[2], "creates_product": create_product,
                "content_sha256": report["content_sha256"], "dependencies": report["dependencies"],
                "items": [{"category": category, **row} for category, row in plan.items.values()]}

    def apply(self, raw, token, accepted, rejected, *, confirmed=False):
        if confirmed is not True:
            raise ValueError("Explicit human confirmation is required")
        doc, report = _load(raw)
        dependencies = report["dependencies"]
        digest = report["content_sha256"]
        with self._connection() as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            authority = review_storage.authority(db)
            accepted, rejected = _selection(dependencies, accepted, rejected)
            accepted_set = set(accepted)
            if any(set(dependencies[item]) - accepted_set for item in accepted):
                raise ValueError("Accepted item has an unapproved dependency")
            previous = _receipt(db, doc, digest, accepted, rejected)
            if previous is not None:
                return previous
            preview = self.previews.get(token)
            if (not preview or preview.digest != digest or preview.authority != authority
                    or preview.path != self.path or preview.expires <= time.monotonic()):
                raise ValueError("Preview is stale, modified or expired; review a fresh preview")
            if projection.state(db)["status"] != "current":
                raise ValueError("Projection is stale; review a fresh preview")
            plan = _Plan(db, doc, create_product=preview.create_product)
            plan.check(authority[2])
            now = datetime.now(timezone.utc).isoformat()
            plan.write(accepted_set, dependencies, now)
            label_storage.sync(db)
            db.execute("UPDATE knowledge_projection SET generation=generation+1, projected_generation=generation+1")
            receipt = {"status": "ok", "receipt_id": secrets.token_hex(16), "schema_version": "2.0",
                       "proposal_id": doc["proposal_id"], "product_id": doc["product_id"],
                       "workspace_id": authority[0], "incarnation": authority[1], "preview_id": token,
                       "content_sha256": digest, "previous_generation": authority[2],
                       "generation": authority[2] + 1, "applied_at": now,
                       "accepted_ids": accepted, "rejected_ids": rejected,
                       "evidence_ids": {item: plan.passages[item].evidence_id
                                        for item in accepted if item in plan.passages}}
            db.execute("INSERT INTO native_proposal_receipts VALUES (?,?,?,?)",
                       (doc["proposal_id"], doc["product_id"], digest, _json(receipt)))
        self.previews.pop(token, None)
        return receipt

    def receipt(self, raw, accepted, rejected):
        doc, report = _load(raw)
        accepted, rejected = _selection(report["dependencies"], accepted, rejected)
        with self._connection() as db:
            db.execute("BEGIN")
            review_storage.authority(db)
            result = _receipt(db, doc, report["content_sha256"], accepted, rejected)
            if result is None:
                raise ValueError("No matching committed receipt in this workspace")
            return result


class _Plan:
    def __init__(self, db, doc, *, create_product):
        self.db, self.doc, self.product = db, doc, doc["product_id"]
        self.create_product = create_product
        self.items = {row["item_id"]: (category, row) for category in proposal_v2.ROW_LIMITS
                      for row in doc.get(category, ())}
        self.passages = {}
        self.pins = {item: set() for item in self.items}

    def _rows(self, sql, *args):
        return self.db.execute(sql, (self.product, *args)).fetchall()

    def _workspace_entity(self, identity, expected, item):
        rows = self._rows("""SELECT entity_type, legacy_version_id FROM knowledge_revisions
                           WHERE product_id=? AND category='entity' AND identity_id=?""", identity)
        types = {kind for kind, _ in rows if kind is not None}
        if len(types) != 1 or expected is not None and expected not in types:
            raise ValueError("Workspace entity is missing, untyped or has an incompatible type")
        self.pins[item].update(version for _, version in rows if version)
        return identity

    def entity(self, ref, item):
        if ref["kind"] == "local":
            return self.items[ref["id"]][1]["entity_id"]
        return self._workspace_entity(ref["id"], ref["entity_type"], item)

    def version(self, identity, item, *, source_id=None):
        rows = self._rows("""SELECT source_id, version_id, legacy_version_id, content, content_sha256
                           FROM knowledge_source_versions WHERE product_id=? AND version_id=?""", identity)
        if not rows or source_id is not None and rows[0][0] != source_id:
            raise ValueError("Workspace source version is missing or belongs to another source or product")
        source, version, legacy, content, digest = rows[0]
        if legacy:
            self.pins[item].add(legacy)
            stored = self.db.execute("SELECT payload FROM versions WHERE version_id=?", (legacy,)).fetchone()
            if stored is None:
                raise ValueError("Missing authoritative legacy source")
            return evidence.legacy_revision(json.loads(stored[0]) | {"version_id": legacy})
        return evidence.SourceRevision(source, version, content, digest)

    def _passage(self, item, row):
        source = row["source"]
        if source["kind"] == "workspace":
            revision = self.version(source["id"], item, source_id=source["source_id"])
        else:
            source_row = self.items[source["id"]][1]
            revision = evidence.SourceRevision(source_row["source_id"], source_row["version_id"],
                                                source_row["content"].encode(), source_row["sha256"])
        locator = evidence.Locator(**row["locator"])
        reference = evidence.EvidenceReference(revision.source_id, revision.version_id, locator, row["quote"],
                                               quote_sha256=row.get("quote_sha256"),
                                               origin=revision.origin if locator.kind == "$.text" else None)
        result = evidence.resolve(reference, {(revision.source_id, revision.version_id): revision})
        if result.status != "resolved":
            raise ValueError("Workspace evidence could not resolve exactly: " + result.status)
        if locator.kind != "$.text":
            existing = self._rows("""SELECT version_id, span_id, start_line, end_line, quote
                                     FROM knowledge_passages WHERE product_id=? AND evidence_id=?""",
                                  reference.evidence_id)
            if existing and existing[0] != (revision.version_id, locator.kind, locator.start_line,
                                            locator.end_line, reference.quote):
                raise ValueError("Existing evidence identity does not match the verified passage")
        self.passages[item] = reference

    def _scope(self, value, item):
        if value is None:
            return None
        mapped = {"state": value["state"]}
        expected = {"customer_segment": "segment", "user_segment": "user_segment",
                    "release": "release", "workflow": "workflow"}
        for clause in ("include", "exclude"):
            if clause in value:
                mapped[clause] = {axis: [
                    self._attribute_ref(ref, item, "entity", expected[axis]) for ref in values
                ] if axis in expected else values for axis, values in value[clause].items()}
        return mapped

    def _attribute_ref(self, value, item, category, expected=None):
        kind, identity = value.split(":", 1)
        if kind == "local":
            if category == "evidence":
                return self.passages[identity].evidence_id
            return self.items[identity][1]["version_id" if category == "source" else "entity_id"]
        if category == "entity":
            return self._workspace_entity(identity, expected, item)
        if category == "source":
            return self.version(identity, item).version_id
        found = self._rows("""SELECT version_id, span_id, start_line, end_line, quote FROM knowledge_passages
                              WHERE product_id=? AND evidence_id=?""", identity)
        if not found:
            raise ValueError("Workspace evidence reference is missing")
        version, span, start, end, quote = found[0]
        source = self.version(version, item)
        locator = evidence.Locator("$.text") if span == "text" else evidence.Locator("line_range", start, end)
        reference = evidence.EvidenceReference(source.source_id, version, locator,
                                               source.stored_text if span == "text" else quote,
                                               origin=source.origin if span == "text" else None)
        if evidence.resolve(reference, {(source.source_id, version): source}).status != "resolved":
            raise ValueError("Workspace evidence reference cannot be verified")
        return identity

    def _attributes(self, orig, item):
        from .attributes import ENTITY_ATTRIBUTES

        mapped = {}
        for key, value in orig.get("attributes", {}).items():
            if value is not None and ENTITY_ATTRIBUTES[orig["entity_type"]][key] == "reference":
                value = self._attribute_ref(value, item, "source")
            elif isinstance(value, dict) and "kind" in value:
                value = value.copy()
                if "population" in value:
                    value["population"] = self._scope(value["population"], item)
                for field, category, expected in (("metric_ref", "entity", "metric"), ("source_ref", "evidence", None)):
                    if value.get(field) is not None:
                        value[field] = self._attribute_ref(value[field], item, category, expected)
            mapped[key] = value
        return mapped

    def _previous(self, row, category, identity, item):
        ref = row.get("previous")
        if not ref:
            return None
        if ref["kind"] == "local":
            return self.items[ref["id"]][1]["version_id" if category == "sources" else "revision_id"]
        if category == "sources":
            return self.version(ref["id"], item, source_id=identity).version_id
        prior = self._rows("""SELECT legacy_version_id FROM knowledge_revisions
                            WHERE product_id=? AND category='entity' AND identity_id=? AND revision_id=?""",
                           identity, ref["id"])
        if not prior:
            raise ValueError("Workspace predecessor revision is missing for the referenced entity")
        if prior[0][0]:
            self.pins[item].add(prior[0][0])
        return ref["id"]

    def check(self, generation):
        present = self._rows("SELECT 1 FROM knowledge_products WHERE product_id=?")
        if present and self.create_product:
            raise ValueError("Product already exists; review without --create-product")
        if not present and not self.create_product:
            raise ValueError("Product is not established; use explicit --create-product for a new local product")
        if "base_revision" in self.doc and self.doc["base_revision"] != str(generation):
            raise ValueError("Proposal base_revision does not match the current workspace generation")
        if self.db.execute("SELECT 1 FROM graph_proposal_jobs WHERE proposal_id=?",
                           (self.doc["proposal_id"],)).fetchone():
            raise ValueError("Proposal ID is already used by a legacy receipt")
        for item, (category, row) in self.items.items():
            if category == "evidence_references":
                self._passage(item, row)
        for item, (category, row) in self.items.items():
            if category == "sources":
                if self._rows("SELECT 1 FROM knowledge_source_versions WHERE product_id=? AND version_id=?", row["version_id"]):
                    raise ValueError("Source version already exists; reference the immutable workspace version")
                self._previous(row, category, row["source_id"], item)
            elif category in ("entities", "claims", "relations"):
                kind, key = {"entities": ("entity", "entity_id"), "claims": ("claim", "claim_id"),
                             "relations": ("relation", "relation_id")}[category]
                if self._rows("SELECT 1 FROM knowledge_identities WHERE product_id=? AND category=? AND identity_id=?",
                              kind, row[key]):
                    raise ValueError("Knowledge identity already exists; use a supported revision reference")
                for field in ("subject", "object"):
                    if field in row:
                        self.entity(row[field], item)
            elif category == "entity_revisions":
                identity = self.entity(row["entity"], item)
                self._previous(row, category, identity, item)
                if row["entity"]["kind"] == "local" and row["revision_id"] == identity:
                    raise ValueError("Revision ID conflicts with the entity's initial revision")
                if self._rows("""SELECT 1 FROM knowledge_revisions WHERE product_id=? AND category='entity'
                              AND identity_id=? AND revision_id=?""", identity, row["revision_id"]):
                    raise ValueError("Entity revision already exists")
                if row["entity"]["kind"] == "workspace" and "previous" not in row:
                    raise ValueError("Existing entity revision requires an explicit predecessor")
                self._attributes(row, item)
            elif category == "lineage" and self._rows(
                "SELECT 1 FROM knowledge_evidence_lineage WHERE product_id=? AND lineage_id=?", item
            ):
                raise ValueError("Lineage item identity already exists")
            self._scope(row.get("applicability"), item)

    def write(self, accepted, dependencies, now):
        if self.create_product:
            self.db.execute("INSERT INTO knowledge_products VALUES (?)", (self.product,))
        pending = {item: set(dependencies[item]) for item in sorted(accepted)}
        while pending:
            ready = [item for item, remaining in pending.items() if not remaining]
            if not ready:
                raise ValueError("Selected proposal dependencies contain a cycle")
            for item in ready:
                self._write_one(item, now)
                review_storage.pin(self.db, self.product, self.pins[item])
                del pending[item]
            for remaining in pending.values():
                remaining.difference_update(ready)

    def _write_one(self, item, now):
        category, row = self.items[item]
        product, db = self.product, self.db
        effective = row.get("effective") or {}
        if category == "sources":
            source, version = row["source_id"], row["version_id"]
            db.execute("INSERT OR IGNORE INTO knowledge_sources VALUES (?,?)", (product, source))
            db.execute("""
                INSERT INTO knowledge_source_versions
                    (product_id, source_id, version_id, previous_version_id, content, content_sha256,
                     effective_at, effective_end, effective_precision, recorded_at, metadata)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (product, source, version, self._previous(row, category, source, item),
                  row["content"].encode(), row["sha256"], effective.get("start"),
                  effective.get("end"), effective.get("precision"), now,
                  _json({k: v for k, v in row.items() if k != "content"})))
            return
        if category == "evidence_references":
            ref = self.passages[item]
            existing = self._rows("""SELECT version_id FROM knowledge_passages
                                     WHERE product_id=? AND evidence_id=?""", ref.evidence_id)
            if existing:
                if existing[0][0] != ref.version_id:
                    raise ValueError("Evidence identity collision")
                return
            db.execute("INSERT INTO knowledge_passages VALUES (?,?,?,?,?,?,?)",
                       (product, ref.evidence_id, ref.version_id,
                        "text" if ref.locator.kind == "$.text" else ref.locator.kind,
                        ref.locator.start_line, ref.locator.end_line, ref.quote))
            return
        if category == "lineage":
            db.execute("INSERT INTO knowledge_evidence_lineage VALUES (?,?,?,?,?,?,?)",
                       (product, item, row["kind"], self.passages[row["subject"]].evidence_id,
                        self.passages[row["related"]].evidence_id, now, _json(row)))
            db.executemany("INSERT INTO knowledge_lineage_basis VALUES (?,?,?)",
                           ((product, item, self.passages[ref].evidence_id) for ref in row.get("basis", ())))
            return
        subject = object_ = predicate = previous = attrs = entity_type = None
        if category == "entity_revisions":
            kind = "entity"
            identity = self.entity(row["entity"], item)
            revision = row["revision_id"]
            entity_type = row["entity_type"]
            previous = self._previous(row, category, identity, item)
            if previous is None and row["entity"]["kind"] == "local":
                previous = identity
            attrs = self._attributes(row, item) if "attributes" in row else None
        else:
            kind, key = {"entities": ("entity", "entity_id"), "claims": ("claim", "claim_id"),
                         "relations": ("relation", "relation_id")}[category]
            identity = row[key]
            revision = identity
            db.execute("INSERT INTO knowledge_identities VALUES (?,?,?)", (product, kind, identity))
            entity_type = row.get("type")
            if "subject" in row:
                subject = self.entity(row["subject"], item)
            if "object" in row:
                object_ = self.entity(row["object"], item)
                predicate = row["predicate"]
        scope = self._scope(row.get("applicability"), item)
        db.execute("""
            INSERT INTO knowledge_revisions (
                product_id,category,identity_id,revision_id,previous_revision_id,entity_type,predicate,
                subject_id,object_id,effective_at,effective_end,effective_precision,recorded_at,
                attributes,applicability,metadata
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (product, kind, identity, revision, previous, entity_type, predicate, subject, object_,
              effective.get("start"), effective.get("end"), effective.get("precision"), now,
              _json(attrs) if attrs is not None else None, _json(scope) if scope is not None else None, _json(row)))
        db.executemany("INSERT INTO knowledge_revision_evidence VALUES (?,?,?,?,?)",
                       ((product, kind, identity, revision, self.passages[ref].evidence_id) for ref in row["evidence"]))
