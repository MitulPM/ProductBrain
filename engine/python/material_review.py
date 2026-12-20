"""One local decision receipt for one material question, separate from policy writes."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

ID = re.compile(r"[a-zA-Z0-9:_-]{1,96}\Z")
PROTECTED = ("existing-paid-editors", "no-new-paid-seat")


class ReviewUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class Work:
    id: str
    depends_on: str | None


def _opaque(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def _wire(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return sha256(_wire(value).encode("ascii")).hexdigest()


class MaterialReview:
    """An in-process owner capability; never construct it from agent input."""

    def __init__(self, db, owner, live, *, enabled=True):
        self.db = db
        self.owner = owner
        self.live = live
        self.enabled = enabled
        self.db.execute("""CREATE TABLE IF NOT EXISTS material_review_receipts (
                        product TEXT NOT NULL, question TEXT NOT NULL,
                        subject TEXT NOT NULL, preview TEXT NOT NULL, answer TEXT NOT NULL,
                        receipt TEXT NOT NULL UNIQUE, PRIMARY KEY(product, question, subject))""")

    def preview(self, product, subject, work):
        if (not _opaque(product) or not _opaque(subject) or not isinstance(work, tuple)
                or len(work) > 64 or any(not isinstance(row, Work) or not _opaque(row.id)
                                       or (row.depends_on is not None and not _opaque(row.depends_on))
                                       for row in work)
                or len({row.id for row in work}) != len(work)):
            raise ReviewUnavailable("This review is unavailable.")
        live = self.live(product, subject)
        if live is None:
            raise ReviewUnavailable("This review is unavailable.")
        revision, protected, prerequisite = live
        if type(revision) is not int or revision < 1:
            raise ReviewUnavailable("This review is unavailable.")
        affected = sorted(row.id for row in work if row.depends_on == "earlier-invitations")
        if not affected:
            raise ReviewUnavailable("No related work is awaiting this choice.")
        eligible = protected == PROTECTED and prerequisite is True
        ready = sorted(row.id for row in work if row.depends_on is None)
        envelope = {"version": 1, "product": product, "subject": subject, "revision": revision,
                    "question": "earlier-invitations",
                    "options": ["include-earlier-invitations", "exclude-earlier-invitations"],
                    "dependent": affected, "unchanged": list(protected), "eligible": eligible}
        existing = self.lookup(product, subject)
        return {"preview": _digest(envelope), "review": envelope, "default": None,
                "independent": ready, "blocked": [] if existing else affected,
                "enabled": self.enabled and eligible and existing is None,
                "previous": existing}

    def lookup(self, product, subject):
        found = self.db.execute(
            "SELECT preview,answer,receipt FROM material_review_receipts WHERE product=? AND question=? AND subject=?",
            (product, "earlier-invitations", subject)).fetchone()
        if not found:
            return None
        raw, answer, receipt = found
        review = json.loads(raw)
        if _digest({"preview": review, "answer": answer}) != receipt:
            raise ReviewUnavailable("The prior receipt is unavailable.")
        return {"review": review, "answer": answer, "receipt": receipt}

    def confirm(self, authority, product, subject, work, preview, answer):
        if authority is not self.owner or not self.enabled:
            raise ReviewUnavailable("Review is unavailable.")
        if answer == "leave-open":
            return {"state": "pending"}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            current = self.preview(product, subject, work)
            review = current["review"]
            if current["preview"] != preview or not current["enabled"] or answer not in review["options"]:
                raise ReviewUnavailable("Reopen the review before choosing.")
            receipt = _digest({"preview": review, "answer": answer})
            self.db.execute(
                "INSERT INTO material_review_receipts VALUES (?,?,?,?,?,?)",
                (product, review["question"], subject, _wire(review), answer, receipt))
            self.db.commit()
            return {"state": "resolved", "receipt": receipt}
        except BaseException:
            self.db.rollback()
            raise
