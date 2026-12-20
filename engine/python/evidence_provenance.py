"""Explicit lineage for exact passage references; never infer independence."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PassageKey:
    reference: str
    first: int
    last: int


def _key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or "\x00" in value:
        raise ValueError("An exact provenance key is required.")
    return value


def _passage(value):
    if (not isinstance(value, PassageKey) or type(value.first) is not int or type(value.last) is not int
            or not 1 <= value.first <= value.last <= 20000):
        raise ValueError("An exact bounded passage is required.")
    return _key(value.reference), value.first, value.last


class Provenance:
    def __init__(self, db, resolve):
        self.db = db
        # This resolver must verify exact authorized document/span bytes,
        # not just trust that a supplied citation has a plausible shape.
        self.resolve = resolve
        db.execute("""CREATE TABLE IF NOT EXISTS evidence_origins (
            product TEXT NOT NULL, reference TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
            origin TEXT, relation TEXT NOT NULL, parent TEXT, parent_first INTEGER, parent_last INTEGER,
            PRIMARY KEY(product,reference,first,last))""")
        db.execute("""CREATE TABLE IF NOT EXISTS evidence_assertion_links (
            product TEXT NOT NULL, reference TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
            assertion TEXT NOT NULL,
            PRIMARY KEY(product,reference,first,last,assertion))""")
        db.execute("""CREATE INDEX IF NOT EXISTS provenance_assertion_lookup
                    ON evidence_assertion_links(product,assertion,reference,first,last)""")

    def read(self, product, passage):
        row = self.db.execute("""SELECT origin,relation,parent,parent_first,parent_last
                                 FROM evidence_origins
                                 WHERE product=? AND reference=? AND first=? AND last=?""",
                              (_key(product), *_passage(passage))).fetchone()
        if row is None:
            return None
        return {"origin":row[0], "relation":row[1],
                "parent":None if row[2] is None else PassageKey(*row[2:5])}

    def add(self, product, passage, *, origin=None, relation="original", parent=None):
        if not self.db.in_transaction:
            raise RuntimeError("A local write transaction is required.")
        product = _key(product)
        locator = _passage(passage)
        if relation not in ("original","correction","derivation") or (
                (relation == "original") != (parent is None)):
            raise ValueError("A correction or derivation needs its exact prior passage.")
        if not self.resolve(product,passage):
            raise ValueError("The exact passage is unavailable.")
        if parent is None:
            parent_tuple = (None,None,None)
            if origin is not None:
                _key(origin)
        else:
            if origin is not None or parent == passage:
                raise ValueError("Lineage determines the origin of this passage.")
            parent_tuple = _passage(parent)
            previous = self.read(product,parent)
            if previous is None or not self.resolve(product,parent):
                raise ValueError("The exact parent passage is unavailable.")
            origin = previous["origin"]
        self.db.execute("INSERT INTO evidence_origins VALUES (?,?,?,?,?,?,?,?,?)",
                        (product,*locator,origin,relation,*parent_tuple))

    def link(self, product, passage, assertion):
        if not self.db.in_transaction:
            raise RuntimeError("A local write transaction is required.")
        if self.read(product,passage) is None or not self.resolve(product,passage):
            raise ValueError("The exact passage is unavailable.")
        self.db.execute("INSERT OR IGNORE INTO evidence_assertion_links VALUES (?,?,?,?,?)",
                        (_key(product),*_passage(passage),_key(assertion)))

    def affected(self, product, passage, *, limit=20):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("A bounded reverse link lookup is required.")
        if not self.resolve(product,passage):
            return {"assertions":[],"truncated":False}
        rows = self.db.execute("""SELECT assertion FROM evidence_assertion_links
                                  WHERE product=? AND reference=? AND first=? AND last=?
                                  ORDER BY assertion LIMIT ?""",
                               (_key(product),*_passage(passage),limit+1)).fetchall()
        return {"assertions":[r[0] for r in rows[:limit]],"truncated":len(rows)>limit}

    def _visible_origin(self, product, item):
        # Do not use an origin inherited from a revoked ancestor. Cap the
        # acceptance chain defensively; a capped path is not corroboration.
        visited = set()
        for _ in range(24):
            if item in visited or not self.resolve(product,item):
                return None
            visited.add(item)
            entry = self.read(product,item)
            if entry is None:
                return None
            if entry["parent"] is None:
                return entry["origin"]
            item = entry["parent"]
        return None

    def summary(self, product, assertion, *, enabled=True, limit=40):
        if type(enabled) is not bool or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("A bounded evidence projection is required.")
        # One indexed read snapshot; quote access is revalidated before publication.
        rows = self.db.execute("""SELECT l.reference,l.first,l.last,o.origin,o.relation,
                                         o.parent,o.parent_first,o.parent_last
                                  FROM evidence_assertion_links l JOIN evidence_origins o
                                  ON (l.product,l.reference,l.first,l.last)=(o.product,o.reference,o.first,o.last)
                                  WHERE l.product=? AND l.assertion=?
                                  ORDER BY l.reference,l.first,l.last LIMIT ?""",
                               (_key(product),_key(assertion),limit+1)).fetchall()
        visible = []
        for row in rows[:limit]:
            passage = PassageKey(*row[:3])
            if self.resolve(product,passage):
                parent = None if row[5] is None else PassageKey(*row[5:8])
                visible_parent = parent if parent and self.resolve(product,parent) else None
                visible.append({"passage":passage,"relation":row[4],
                                "origin":self._visible_origin(product,passage),
                                "parent":visible_parent})
        partial = len(rows)>limit or len(visible)<min(limit,len(rows))
        return {"quotes":visible,"known_origins":len({r["origin"] for r in visible if r["origin"] is not None})
                if enabled and not partial else None,
                "unknown_independence":sum(r["origin"] is None for r in visible)
                if enabled and not partial else None, "partial":partial}
