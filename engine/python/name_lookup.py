"""Bounded index for read-only, already-authorized product-name lookups."""
from dataclasses import dataclass
import unicodedata

_SCHEMA = """
CREATE TABLE IF NOT EXISTS indexed_names (
  product TEXT NOT NULL,
  cohort TEXT NOT NULL,
  normalized TEXT NOT NULL,
  identity TEXT NOT NULL,
  label TEXT NOT NULL,
  exact_name INTEGER NOT NULL CHECK (exact_name IN (0, 1)),
  PRIMARY KEY (product, cohort, normalized, identity)
);
CREATE INDEX IF NOT EXISTS indexed_primary_names
  ON indexed_names (product, cohort, normalized, identity) WHERE exact_name=1;
CREATE TABLE IF NOT EXISTS indexed_identity_revisions (
  product TEXT NOT NULL,
  cohort TEXT NOT NULL,
  identity TEXT NOT NULL,
  revision TEXT NOT NULL,
  label TEXT NOT NULL,
  PRIMARY KEY (product, cohort, identity, revision)
);
"""


def normalize(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160:
        raise ValueError("Enter a name of up to 160 characters.")
    normalized = " ".join(unicodedata.normalize("NFC", value).casefold().split())
    if not normalized or len(normalized) > 256 or any(unicodedata.category(c)[0] == "C" for c in normalized):
        raise ValueError("This label cannot be indexed.")
    return normalized


@dataclass(frozen=True)
class Page:
    product: str
    cohort: str
    term: str
    expanded: bool
    last: str


class NameLookup:
    def __init__(self, db):
        self.db = db
        # Joining an existing caller transaction must not commit it.
        for statement in _SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)

    def exact(self, product, cohort, identity, *, revision=None, limit=20):
        """Resolve an opaque ID in scope without ranking incomparable versions.

        A pinned revision is an exact read. An unpinned ID returns a bounded
        revision set; ordering by opaque key is never a recency claim.
        """
        keys = (product, cohort, identity) + (() if revision is None else (revision,))
        if (any(not isinstance(key, str) or not 1 <= len(key) <= 160 for key in keys)
                or type(limit) is not int or not 1 <= limit <= 50):
            raise ValueError("A bounded product, cohort and exact key are required.")
        if revision is None:
            rows = self.db.execute(
                """SELECT revision,label FROM indexed_identity_revisions
                   WHERE product=? AND cohort=? AND identity=?
                   ORDER BY revision LIMIT ?""",
                (*keys, limit + 1),
            ).fetchall()
        else:
            rows = self.db.execute(
                """SELECT revision,label FROM indexed_identity_revisions
                   WHERE product=? AND cohort=? AND identity=? AND revision=?""",
                keys,
            ).fetchall()
        return {
            "candidates":[{"identity":identity, "revision":version, "label":label}
                          for version, label in rows[:limit]],
            "truncated":len(rows) > limit,
        }

    def lookup(self, product, cohort, label, *, expanded=False, after=None, limit=20):
        if (not isinstance(product, str) or not product or not isinstance(cohort, str) or not cohort
                or type(limit) is not int or not 1 <= limit <= 50 or type(expanded) is not bool):
            raise ValueError("A bounded product, cohort and page are required.")
        term = normalize(label)
        last = ""
        if after is not None:
            if not isinstance(after, Page) or (after.product, after.cohort, after.term, after.expanded) != (
                product, cohort, term, expanded,
            ):
                raise ValueError("The cursor belongs to another search.")
            last = after.last
        # Server chooses one fixed SQL clause; inputs are always bound.
        primary = "" if expanded else "AND exact_name=1"
        rows = self.db.execute(
            f"""SELECT identity,label,exact_name FROM indexed_names
                WHERE product=? AND cohort=? AND normalized=? AND identity>? {primary}
                ORDER BY identity LIMIT ?""",
            (product, cohort, term, last, limit + 1),
        ).fetchall()
        items = [{"identity":ident, "label":shown, "alias":not is_exact} for ident, shown, is_exact in rows[:limit]]
        next_page = Page(product, cohort, term, expanded, items[-1]["identity"]) if len(rows) > limit else None
        # Never choose an identity for the user, even for a single candidate.
        return {"candidates":items, "next":next_page}
