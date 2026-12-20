"""Typed relationship reads over an append-only, product-scoped graph."""

from dataclasses import dataclass

# Exact v1 IDs. Reverse labels are display only, not new predicates.
PREDICATES = {
    "SUPPORTS": ("Supported by", "shared"),
    "CONTRADICTS": ("Challenged by", "comparable"),
    "MOTIVATES": ("Motivated by", "cross_scope"),
    "ADDRESSES": ("Addressed by", "shared"),
    "DEPENDS_ON": ("Prerequisite for", "shared"),
    "RELATES_TO": ("Related to", "cross_scope"),
    "MEASURES": ("Measured by", "shared"),
    "VALIDATES": ("Validated by", "comparable"),
    "INVALIDATES": ("Invalidated by", "comparable"),
    "SUPERSEDES": ("Superseded by", "shared"),
    "INFLUENCES": ("Influenced by", "cross_scope"),
    "DERIVED_FROM": ("Source for", "cross_scope"),
    "IMPLEMENTED_BY": ("Implements", "shared"),
    "AFFECTS": ("Affected by", "cross_scope"),
}


@dataclass(frozen=True)
class Endpoint:
    identity: str
    revision: str


@dataclass(frozen=True)
class Cursor:
    product: str
    cohort: str
    node: Endpoint
    direction: str
    snapshot: int
    last: int


def _key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("An exact graph key is required.")
    return value


def _endpoint(value):
    if not isinstance(value, Endpoint):
        raise ValueError("An exact endpoint revision is required.")
    return _key(value.identity), _key(value.revision)


class Relations:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS relation_nodes (
                      product TEXT NOT NULL, identity TEXT NOT NULL, revision TEXT NOT NULL,
                      cohort TEXT NOT NULL, applicability TEXT,
                      PRIMARY KEY(product,identity,revision))""")
        db.execute("""CREATE TABLE IF NOT EXISTS relation_edges (
                      seq INTEGER PRIMARY KEY, product TEXT NOT NULL, edge TEXT NOT NULL,
                      src TEXT NOT NULL, src_rev TEXT NOT NULL, dst TEXT NOT NULL, dst_rev TEXT NOT NULL,
                      predicate TEXT NOT NULL, evidence TEXT NOT NULL, UNIQUE(product,edge))""")
        db.execute("CREATE INDEX IF NOT EXISTS relations_out ON relation_edges(product,src,src_rev,seq)")
        db.execute("CREATE INDEX IF NOT EXISTS relations_in ON relation_edges(product,dst,dst_rev,seq)")
        db.execute("CREATE INDEX IF NOT EXISTS relations_snapshot ON relation_edges(product,seq)")

    def node(self, product, endpoint, cohort, applicability):
        values = (_key(product), *_endpoint(endpoint), _key(cohort),
                  None if applicability is None else _key(applicability))
        self.db.execute("INSERT INTO relation_nodes VALUES (?,?,?,?,?)", values)

    def _node_scope(self, product, endpoint):
        return self.db.execute("""SELECT cohort,applicability FROM relation_nodes
                                  WHERE product=? AND identity=? AND revision=?""",
                               (_key(product), *_endpoint(endpoint))).fetchone()

    def node_scope(self, product, endpoint):
        """Read exact scoped membership from the existing relation node."""
        return self._node_scope(product, endpoint)

    def generation(self, product):
        """Index-backed immutable edge high-water mark for one product."""
        return self.db.execute("SELECT coalesce(max(seq),0) FROM relation_edges WHERE product=?",
                               (_key(product),)).fetchone()[0]

    def link(self, product, edge, source, target, predicate, evidence):
        if predicate not in PREDICATES or source == target:
            raise ValueError("Use a known relationship and two distinct exact endpoints.")
        if not self._node_scope(product, source) or not self._node_scope(product, target):
            raise ValueError("A relationship endpoint is unavailable.")
        self.db.execute("""INSERT INTO relation_edges(product,edge,src,src_rev,dst,dst_rev,predicate,evidence)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (_key(product), _key(edge), *_endpoint(source), *_endpoint(target),
                         predicate, _key(evidence)))

    def exact(self, product, cohort, edge):
        r = self.db.execute("""SELECT e.edge,e.src,e.src_rev,e.dst,e.dst_rev,e.predicate,e.evidence
                               FROM relation_edges e
                               JOIN relation_nodes a ON (a.product,a.identity,a.revision)=(e.product,e.src,e.src_rev)
                               JOIN relation_nodes b ON (b.product,b.identity,b.revision)=(e.product,e.dst,e.dst_rev)
                               WHERE e.product=? AND e.edge=? AND a.cohort IN ('all',?) AND b.cohort IN ('all',?)""",
                            (_key(product),_key(edge),_key(cohort),cohort)).fetchone()
        return None if r is None else self._row(r)

    @staticmethod
    def _row(row):
        return {"edge":row[0],"source":Endpoint(*row[1:3]),"target":Endpoint(*row[3:5]),
                "predicate":row[5],"evidence":row[6],
                "relation_kind":{"CONTRADICTS":"symmetric_conflict", "RELATES_TO":"symmetric_association"}
                                .get(row[5],"directed")}

    def page(self, product, cohort, node, *, direction="out", after=None, snapshot=None, limit=20, enabled=True):
        product, cohort = _key(product), _key(cohort)
        identity, revision = _endpoint(node)
        if (direction not in ("out","in") or type(limit) is not int or not 1 <= limit <= 50
                or type(enabled) is not bool):
            raise ValueError("A bounded directed relationship query is required.")
        if not enabled:
            return {"state":"expansion_off","edges":[],"next":None,"snapshot":None}
        known = self.generation(product)
        if snapshot is None:
            snapshot = after.snapshot if isinstance(after,Cursor) else known
        if type(snapshot) is not int or not 0 <= snapshot <= known:
            raise ValueError("Invalid graph snapshot.")
        last = 0
        if after is not None:
            if (not isinstance(after, Cursor) or (after.product,after.cohort,after.node,after.direction,after.snapshot)
                    != (product,cohort,node,direction,snapshot)
                    or type(after.last) is not int or not 1 <= after.last <= snapshot):
                raise ValueError("The cursor belongs to another graph query.")
            last = after.last
        col, idx, other = ("src","relations_out","dst") if direction == "out" else ("dst","relations_in","src")
        # Only these fixed identifiers are interpolated; keys are bound.
        rows = self.db.execute(f"""SELECT e.edge,e.src,e.src_rev,e.dst,e.dst_rev,e.predicate,e.evidence,e.seq,
                                          current.cohort,current.applicability,peer.cohort,peer.applicability
                                   FROM relation_edges e INDEXED BY {idx}
                                   JOIN relation_nodes current ON
                                        (current.product,current.identity,current.revision)=(e.product,e.{col},e.{col}_rev)
                                   JOIN relation_nodes peer ON
                                        (peer.product,peer.identity,peer.revision)=(e.product,e.{other},e.{other}_rev)
                                   WHERE e.product=? AND e.{col}=? AND e.{col}_rev=? AND e.seq>? AND e.seq<=?
                                     AND current.cohort IN ('all',?) AND peer.cohort IN ('all',?)
                                   ORDER BY e.seq LIMIT ?""",
                               (product,identity,revision,last,snapshot,cohort,cohort,limit+1)).fetchall()
        visible = []
        for row in rows[:limit]:
            result = self._row(row)
            label, policy = PREDICATES[row[5]]
            comparable = row[8] == row[10] and row[9] is not None and row[9] == row[11]
            result["overlap"] = ("incomparable" if policy == "comparable" and not comparable
                                 else "shared" if row[8] == row[10] or "all" in (row[8],row[10])
                                 else "cross_scope")
            result["reverse_label"] = label if direction == "in" else None
            visible.append(result)
        onward = Cursor(product,cohort,node,direction,snapshot,rows[limit-1][7]) if len(rows)>limit else None
        return {"state":"page","edges":visible,"next":onward,"snapshot":snapshot}

    def trace(self, product, cohort, root, *, width=8, depth=2):
        if type(depth) is not int or not 1 <= depth <= 2 or type(width) is not int or not 1 <= width <= 12:
            raise ValueError("Trace must be bounded.")
        scope = self._node_scope(product, root)
        if scope is None or scope[0] not in ("all",_key(cohort)):
            return {"state":"unavailable"}
        visited = {root}
        queue = [(root,())]
        snapshot = None
        edges, paths = [], []
        truncated = repeated = False
        for level in range(depth):
            frontier = []
            for node, receipt in queue:
                view = self.page(product,cohort,node,snapshot=snapshot,limit=width)
                snapshot = view["snapshot"]
                truncated |= view["next"] is not None
                for edge in view["edges"]:
                    edges.append(edge)
                    if edge["overlap"] != "shared" or edge["predicate"] != "DEPENDS_ON":
                        # Keep evidence visible without inferring a dependency.
                        continue
                    target = edge["target"]
                    if target in visited:
                        repeated = True
                        continue
                    visited.add(target)
                    path = (*receipt, (edge["edge"],edge["evidence"]))
                    paths.append({"node":target,"receipt":path})
                    frontier.append((target,path))
            queue = frontier
        if queue:
            truncated |= any(self.page(product,cohort,node,snapshot=snapshot,limit=1)["edges"]
                             for node,_ in queue)
        return {"state":"trace","edges":edges,"paths":paths,"truncated":truncated,
                "revisited":repeated,"width":width,"depth":depth,"snapshot":snapshot}
