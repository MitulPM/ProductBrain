"""Append-only reviewed links between exact, immutable identity revisions.

The trusted owner boundary must construct the review. This module is not
an API and a request fingerprint is not an authorization credential.
"""
from dataclasses import dataclass
import hashlib
import json
import uuid


@dataclass(frozen=True)
class Endpoint:
    cohort: str
    identity: str
    revision: str


@dataclass(frozen=True)
class OwnerReview:
    product: str
    review_id: str
    fingerprint: str


def _key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or "\x00" in value:
        raise ValueError("A complete immutable reference is required.")
    return value


def _endpoint(value):
    if not isinstance(value, Endpoint):
        raise ValueError("An exact endpoint is required.")
    return tuple(map(_key, (value.cohort, value.identity, value.revision)))


def fingerprint(product, left, right, *, withdraw=None):
    body = ["name-association-v1", _key(product), _endpoint(left),
            _endpoint(right), None if withdraw is None else _key(withdraw)]
    return hashlib.sha256(json.dumps(body, separators=(",", ":")).encode("ascii")).hexdigest()


class NameAssociations:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS name_association_receipts (
            product TEXT NOT NULL, receipt TEXT NOT NULL, review TEXT NOT NULL,
            fingerprint TEXT NOT NULL, left_cohort TEXT NOT NULL,
            left_id TEXT NOT NULL, left_revision TEXT NOT NULL,
            right_cohort TEXT NOT NULL, right_id TEXT NOT NULL, right_revision TEXT NOT NULL,
            withdraws TEXT,
            PRIMARY KEY (product, receipt), UNIQUE (product, review),
            UNIQUE (product, withdraws)
        )""")
        db.execute("""CREATE INDEX IF NOT EXISTS name_association_left
                   ON name_association_receipts (product,left_cohort,left_id,left_revision,receipt)
                   WHERE withdraws IS NULL""")

    def related(self, product, endpoint, *, expanded=False, limit=20):
        """Return reviewed links as suggestions, never a replacement identity."""
        if type(expanded) is not bool or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("A bounded review expansion is required.")
        args = (_key(product), *_endpoint(endpoint))
        if not expanded:
            return {"candidates": [], "truncated": False}
        rows = self.db.execute(
            """SELECT a.receipt,a.right_cohort,a.right_id,a.right_revision
               FROM name_association_receipts a
               WHERE a.product=? AND a.left_cohort=? AND a.left_id=? AND a.left_revision=?
                 AND a.withdraws IS NULL AND NOT EXISTS (
                   SELECT 1 FROM name_association_receipts w
                   WHERE w.product=a.product AND w.withdraws=a.receipt)
               ORDER BY a.receipt LIMIT ?""", (*args, limit + 1),
        ).fetchall()
        return {"candidates":[{"receipt":row[0],"endpoint":Endpoint(*row[1:])}
                              for row in rows[:limit]], "truncated":len(rows) > limit}

    def append(self, product, left, right, *, review, withdraw=None):
        """Return a provisional receipt; caller must commit before exposing it."""
        if not self.db.in_transaction:
            raise RuntimeError("An owner write transaction is required.")
        digest = fingerprint(product, left, right, withdraw=withdraw)
        if (not isinstance(review, OwnerReview) or review.product != product
                or review.fingerprint != digest):
            raise ValueError("This association needs its own matching owner review.")
        review_id = _key(review.review_id)
        pair = _endpoint(left) + _endpoint(right)
        if left.identity == right.identity or left.cohort != right.cohort:
            raise ValueError("Choose two distinct identities within the same cohort.")
        prior = self.db.execute(
            """SELECT receipt,fingerprint FROM name_association_receipts
               WHERE product=? AND review=?""", (product, review_id)
        ).fetchone()
        if prior:
            if prior[1] != digest:
                raise ValueError("The review was already used for another change.")
            return prior[0]
        for endpoint in (left, right):
            if not self.db.execute(
                """SELECT 1 FROM indexed_identity_revisions
                   WHERE product=? AND cohort=? AND identity=? AND revision=?""",
                (product, *_endpoint(endpoint)),
            ).fetchone():
                raise ValueError("An exact endpoint is unavailable.")
        if withdraw is not None:
            target = self.db.execute(
                """SELECT left_cohort,left_id,left_revision,right_cohort,right_id,
                          right_revision,withdraws FROM name_association_receipts
                   WHERE product=? AND receipt=?""", (product, withdraw)
            ).fetchone()
            if target != (*pair, None):
                raise ValueError("Only the exact original association can be withdrawn.")
            if self.db.execute(
                "SELECT 1 FROM name_association_receipts WHERE product=? AND withdraws=?",
                (product, withdraw),
            ).fetchone():
                raise ValueError("This association is already withdrawn.")
        receipt = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO name_association_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (product, receipt, review_id, digest, *pair, withdraw),
        )
        return receipt

    def inspect(self, product, receipt):
        """Read a precise historical receipt, including after withdrawal."""
        row = self.db.execute(
            """SELECT r.left_cohort,r.left_id,r.left_revision,r.right_cohort,r.right_id,
                      r.right_revision,r.withdraws,r.review,r.fingerprint,w.receipt
               FROM name_association_receipts AS r LEFT JOIN name_association_receipts AS w
               ON w.product=r.product AND w.withdraws=r.receipt
               WHERE r.product=? AND r.receipt=?""", (_key(product), _key(receipt))
        ).fetchone()
        if row is None:
            return None
        return {"left":Endpoint(*row[:3]), "right":Endpoint(*row[3:6]), "withdraws":row[6],
                "review":row[7], "fingerprint":row[8], "withdrawn_by":row[9]}
