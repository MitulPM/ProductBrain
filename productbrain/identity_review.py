"""Review one exact identity action without rewriting canonical knowledge."""

import hashlib
import json
import secrets
import time
from datetime import datetime, timezone

from . import entity_lookup, identity_resolution, identity_storage, label_storage, projection, proposal_v2, review_storage
from .identity_labels import comparison_key
from .review_v2 import PREVIEW_SECONDS, ReviewSession, _Preview

_WINDOW_LIMIT = 64
_CEILING = "9999-12-31T23:59:59.999999+00:00"
_ROLES = ("identity_id", "representative_id")


def action(raw):
    if not isinstance(raw, bytes) or len(raw) > 8192:
        raise ValueError("Use an identity review file of at most 8 KiB")
    try:
        doc = json.loads(raw, object_pairs_hook=proposal_v2._strict_object,
                         parse_constant=proposal_v2._reject_constant)
    except (UnicodeError, RecursionError) as error:
        raise ValueError("Invalid identity review JSON") from error
    common = {"version", "operation_id", "kind", "product_id", "identity_id", "rationale"}
    extra = {"add_alias": {"label", "origin"}, "reconcile": {"representative_id"},
             "withdraw_alias": {"reverses"}, "withdraw_equivalence": {"reverses"}}
    if not isinstance(doc, dict) or not isinstance(doc.get("kind"), str) or doc["kind"] not in extra:
        raise ValueError("Unknown identity operation")
    required = common | extra[doc["kind"]]
    optional = {"evidence_id", "effective"} if doc["kind"] == "add_alias" else {"evidence_id"}
    if not required <= doc.keys() or doc.keys() - (required | optional) or doc["version"] != "identity-review/1":
        raise ValueError("Unexpected identity review fields or version")
    for key, value in doc.items():
        if key not in ("rationale", "effective"):
            entity_lookup._key(value)
    if (not isinstance(doc["rationale"], str) or not doc["rationale"].strip()
            or len(doc["rationale"]) > 1200):
        raise ValueError("Provide a review rationale of at most 1,200 characters")
    if doc["kind"] == "add_alias":
        comparison_key(doc["label"])
        if doc["origin"] not in ("reviewed_assertion", "source_explicit"):
            raise ValueError("Unknown alias origin")
        if doc["origin"] == "source_explicit" and "evidence_id" not in doc:
            raise ValueError("Source-explicit aliases require exact evidence")
        if "effective" in doc:
            interval = doc["effective"]
            if (not isinstance(interval, dict) or interval.keys() != {"start", "end", "precision"}
                    or any(not isinstance(value, str) for value in interval.values())):
                raise ValueError("Use an effective interval with precision, start and end")
            proposal_v2._effective(interval)
    return doc, hashlib.sha256(raw).hexdigest()


def associations(reader, identity_id, *, recorded_cutoff=None):
    """Read direct reviewed associations without replacing original identity access."""
    if reader.identity(identity_id) is None:
        return {"status": "not_found", "associations": []}
    if not identity_storage.installed(reader._db):
        return {"status": "requires_migration", "associations": []}
    cutoff = identity_resolution._cutoff(recorded_cutoff)
    windows = [_window(reader._db, reader.product_id, role, identity_id, cutoff) for role in _ROLES]
    return {"status": "incomplete" if any(len(w) > _WINDOW_LIMIT for w in windows) else "complete",
            "associations": [
                dict(operation_id=row[0], member_id=row[1], representative_id=row[2],
                     recorded_at=row[3], withdrawn_by=row[4])
                for window in windows for row in window[:_WINDOW_LIMIT]
            ]}


def _window(db, product, role, identity, cutoff=_CEILING):
    # Call sites supply a fixed indexed role, never an input field or SQL fragment.
    return db.execute(f"""
        WITH recent AS MATERIALIZED (
            SELECT product_id,operation_id,identity_id,representative_id,recorded_key
            FROM identity_review_actions WHERE product_id=? AND kind='reconcile'
              AND {role}=? AND recorded_key<=?
            ORDER BY recorded_key DESC,operation_id DESC LIMIT 65
        )
        SELECT r.operation_id,r.identity_id,r.representative_id,r.recorded_key,w.operation_id
        FROM recent AS r LEFT JOIN identity_review_actions AS w
           ON w.product_id=r.product_id AND w.reverses=r.operation_id AND w.recorded_key<=?
        ORDER BY r.recorded_key DESC,r.operation_id DESC
    """, (product, identity, cutoff, cutoff)).fetchall()


def _receipt(db, doc, digest, workspace):
    cursor = db.execute("SELECT * FROM identity_review_actions WHERE operation_id=?", (doc["operation_id"],))
    row = cursor.fetchone()
    if row is None:
        return None
    receipt = dict(zip((column[0] for column in cursor.description), row))
    if (receipt["product_id"], receipt.pop("operation_sha256"), receipt["workspace_id"]) != (
            doc["product_id"], digest, workspace):
        raise ValueError("Operation ID already has a different committed identity review")
    receipt.pop("category")
    receipt.update(status="ok", content_sha256=digest)
    return receipt


def _check(db, doc, generation):
    product, member, kind = (doc[k] for k in ("product_id", "identity_id", "kind"))
    reader = entity_lookup.EntityReader(db, product, generation)
    if reader.identity(member) is None:
        raise ValueError("Identity is absent from the requested product")
    representative, alias = doc.get("representative_id"), None
    if kind == "add_alias":
        alias = doc["operation_id"]
    if kind == "reconcile":
        if representative == member or reader.identity(representative) is None:
            raise ValueError("Use two distinct identities from the same product")
        for role, identity in (("identity_id", member), ("representative_id", member),
                               ("identity_id", representative)):
            rows = _window(db, product, role, identity)
            if len(rows) > _WINDOW_LIMIT:
                raise ValueError("Association history is incomplete; review cannot safely establish precedence")
            if any(row[4] is None for row in rows):
                raise ValueError("Conflicting or chained representative association")
    if kind.startswith("withdraw_"):
        prior = db.execute("""SELECT kind,identity_id,representative_id,alias_id,recorded_key
                              FROM identity_review_actions WHERE product_id=? AND operation_id=?""",
                           (product, doc["reverses"])).fetchone()
        expected = "add_alias" if kind == "withdraw_alias" else "reconcile"
        if not prior or prior[:2] != (expected, member):
            raise ValueError("Withdrawal must target an accepted action for this identity")
        if prior[4] > label_storage.recorded_key(datetime.now(timezone.utc)):
            raise ValueError("Withdrawal cannot precede the recorded action")
        if db.execute("SELECT 1 FROM identity_review_actions WHERE product_id=? AND reverses=?",
                      (product, doc["reverses"])).fetchone():
            raise ValueError("Action is already withdrawn")
        representative, alias = prior[2:4]
    if "evidence_id" in doc and not db.execute(
            "SELECT 1 FROM knowledge_passages WHERE product_id=? AND evidence_id=?",
            (product, doc["evidence_id"])).fetchone():
        raise ValueError("Supporting evidence is absent from the requested product")
    return reader, representative, alias


def _preview_details(reader, identity, evidence, representative):
    revisions = reader.history(identity, limit=5)
    cards = [{"revision_id": row.revision_id, "label": row.name, "entity_type": row.entity_type,
              "attributes": row.attributes, "recorded_at": row.recorded_at,
              "evidence": reader.evidence(identity, row.revision_id, limit=2).records}
             for row in revisions.records]
    related = []
    if evidence:
        rows = reader._db.execute("""
            WITH refs AS MATERIALIZED (
                SELECT product_id,category,identity_id,revision_id
                FROM knowledge_revision_evidence INDEXED BY knowledge_revision_by_evidence
                WHERE product_id=? AND evidence_id=? LIMIT 65
            )
            SELECT r.category,r.identity_id,r.revision_id,r.subject_id,r.object_id,r.predicate
            FROM refs AS e CROSS JOIN knowledge_revisions AS r
            WHERE r.product_id=e.product_id AND r.category=e.category
              AND r.identity_id=e.identity_id AND r.revision_id=e.revision_id
        """, (reader.product_id, evidence)).fetchall()
        related = [dict(category=row[0], identity_id=row[1], revision_id=row[2], subject_id=row[3],
                        object_id=row[4], predicate=row[5],
                        possible_self_loop=bool(representative and {row[3], row[4]} == {identity, representative}))
                   for row in rows[:64] if identity in row[3:5]]
    alias_rows = reader._db.execute("""SELECT alias_id,identity_id,label,origin
          FROM entity_alias_assertions WHERE product_id=? ORDER BY alias_id LIMIT 65""",
                                       (reader.product_id,)).fetchall()
    return {"alias_examples": [dict(alias_id=row[0], label=row[2], origin=row[3])
                               for row in alias_rows[:64] if row[1] == identity],
            "alias_examples_incomplete": len(alias_rows) > 64,
            "identity_id": identity, "revision_samples": cards, "more_revisions": bool(revisions.next_cursor),
            "reviewed_associations": associations(reader, identity), "evidence_linked_examples": related,
            "impact_complete": False}


class IdentityReviewSession(ReviewSession):
    """Use the same process-local preview authority and database transaction as v2."""

    def preview(self, raw):
        doc, digest = action(raw)
        with self._connection() as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if not identity_storage.installed(db):
                raise ValueError("Run explicit migration 5 before reviewing identities")
            authority = review_storage.authority(db)
            if _receipt(db, doc, digest, authority[0]):
                raise ValueError("Operation already committed; recover the exact receipt")
            review_storage.refresh(db)
            reader, representative, _ = _check(db, doc, authority[2])
            details = [_preview_details(reader, doc["identity_id"], doc.get("evidence_id"), representative)]
            if representative:
                details.append(_preview_details(reader, representative, doc.get("evidence_id"), doc["identity_id"]))
            conflicts = []
            if len(details) == 2:
                left, right = [
                    {key: value for row in item["revision_samples"] for key, value in (row["attributes"] or {}).items()}
                    for item in details
                ]
                conflicts = [dict(attribute=key, member=left[key], representative=right[key])
                             for key in sorted(left.keys() & right.keys()) if left[key] != right[key]]
            token = secrets.token_urlsafe(32)
        self.previews = {token: _Preview(digest, authority, self.path, False, time.monotonic() + PREVIEW_SECONDS)}
        return {"preview_id": token, "workspace_id": authority[0], "incarnation": authority[1],
                "generation": authority[2], "content_sha256": digest, "operation": doc, "identities": details,
                "sampled_attribute_conflicts": conflicts,
                "impact_note": "Bounded revision and cited relationship examples. Original facts and edges stay intact."}

    def apply(self, raw, token, *, confirmed=False):
        if confirmed is not True:
            raise ValueError("Explicit human confirmation is required")
        doc, digest = action(raw)
        with self._connection() as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if not identity_storage.installed(db):
                raise ValueError("Run explicit migration 5 before reviewing identities")
            authority = review_storage.authority(db)
            previous = _receipt(db, doc, digest, authority[0])
            if previous:
                return previous
            preview = self.previews.get(token)
            if (not preview or preview.digest != digest or preview.authority != authority
                    or preview.path != self.path or preview.expires <= time.monotonic()
                    or projection.state(db)["status"] != "current"):
                raise ValueError("Preview is stale, modified or expired; review again")
            _, representative, alias = _check(db, doc, authority[2])
            now = label_storage.recorded_key(datetime.now(timezone.utc))
            if doc["kind"] == "add_alias":
                effective = doc.get("effective", {})
                db.execute("""INSERT INTO entity_alias_assertions
                    (product_id,alias_id,identity_id,label,origin,evidence_id,reviewed_action_id,recorded_at,
                     effective_start,effective_end,effective_precision)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (doc["product_id"], alias, doc["identity_id"], doc["label"], doc["origin"],
                     doc.get("evidence_id"), doc["operation_id"], now, effective.get("start"),
                     effective.get("end"), effective.get("precision")))
            label_storage.sync(db)
            db.execute("""INSERT INTO identity_review_actions
                (operation_id,product_id,kind,identity_id,representative_id,alias_id,evidence_id,
                 reverses,recorded_key,operation_sha256,rationale,workspace_id,incarnation,
                 reviewed_generation,committed_generation,receipt_id,preview_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (doc["operation_id"], doc["product_id"], doc["kind"], doc["identity_id"], representative, alias,
                 doc.get("evidence_id"), doc.get("reverses"), now, digest, doc["rationale"], *authority,
                 authority[2]+1, secrets.token_hex(16), token))
            db.execute("UPDATE knowledge_projection SET generation=generation+1,projected_generation=generation+1")
            receipt = _receipt(db, doc, digest, authority[0])
        self.previews.pop(token, None)
        return receipt

    def receipt(self, raw):
        doc, digest = action(raw)
        with self._connection() as db:
            db.execute("BEGIN")
            if not identity_storage.installed(db):
                raise ValueError("Run explicit migration 5 before recovering identity receipts")
            value = _receipt(db, doc, digest, review_storage.authority(db)[0])
        if value is None:
            raise ValueError("No matching committed identity receipt")
        return value
