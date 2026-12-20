"""Read-only dependency candidates, not predicted or verified consequences.

Callers must already own the filtered stores and approved product/cohort/scope.
No transport or authority grant is defined here.
"""
from dataclasses import asdict, dataclass
import json
from time import monotonic

if __package__:
    from .evidence_store import DamagedRevision, InvalidLocator, MissingRevision
    from .history_clock import instant, key
    from .scoped_relations import Endpoint, Relations
else:
    from evidence_store import DamagedRevision, InvalidLocator, MissingRevision
    from history_clock import instant, key
    from scoped_relations import Endpoint, Relations


@dataclass(frozen=True)
class ImpactQuery:
    product: str
    cohort: str
    applicability: str
    effective_at: str
    known_at: str
    graph_snapshot: int | None = None
    direction: str = "downstream"

    def __post_init__(self):
        for label in (self.product, self.cohort, self.applicability):
            key(label)
        for stamp in (self.effective_at, self.known_at):
            instant(stamp)
        if (self.graph_snapshot is not None and (type(self.graph_snapshot) is not int or self.graph_snapshot < 0)
                or self.direction not in ("downstream", "upstream")):
            raise ValueError("Expected a fixed relation direction and snapshot generation.")


@dataclass(frozen=True)
class Limits:
    width: int = 8
    depth: int = 2
    edges: int = 48
    evidence_bytes: int = 16 * 1024
    payload_bytes: int = 32 * 1024
    wall_ms: int = 250

    def __post_init__(self):
        for value, lower, upper in ((self.width, 1, 12), (self.depth, 1, 3), (self.edges, 1, 96),
                                    (self.evidence_bytes, 1, 128 * 1024), (self.payload_bytes, 2048, 64 * 1024),
                                    (self.wall_ms, 1, 1000)):
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError("Expected bounded impact limits.")


def _json_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def trace(relations: Relations, history, evidence, query: ImpactQuery, root: Endpoint, *,
          inferred_enabled=True, limits=Limits(), clock=monotonic):
    """Follow only exact directional DEPENDS_ON in one known generation.

    Existing relation shape means `source DEPENDS_ON target`: downstream walks
    incoming edges, preserving the actual source/target in the receipt. Each
    immutable relation ID is queried as the historical assertion feature key.
    A single applicable assertion matching the same exact citation is needed.
    Endpoint applicability IDs must exactly match; complex scope intersections
    unsupported by the existing graph remain excluded, never approximated.
    """
    if type(inferred_enabled) is not bool or not isinstance(query, ImpactQuery) or not isinstance(limits, Limits):
        raise ValueError("Expected an authorized dependency query.")
    direction = "in" if query.direction == "downstream" else "out"

    def in_scope(node):
        node_scope = relations.node_scope(query.product, node)
        return node_scope is not None and node_scope[0] in (query.cohort, "all") and node_scope[1] == query.applicability

    if not in_scope(root):
        return {"state":"unavailable"}
    generation = relations.generation(query.product)
    if query.graph_snapshot is not None and query.graph_snapshot != generation:
        return {"state":"stale", "refresh_required":True}

    start = clock()
    result = {"state":"trace" if inferred_enabled else "direct_only", "paths":[], "direct_relations":[],
              "omitted_frontier":[], "partial":False, "cycle":False, "snapshot":generation,
              "edges_examined":0, "evidence_bytes":0, "payload_bytes":0, "inference":"dependency_candidates_only",
              "direction":query.direction,"effective_at":query.effective_at,"known_at":query.known_at}
    seen = {root}
    omission_keys = set()

    def include(collection, item):
        result[collection].append(item)
        # Reserve room for final counters/flags. No unbounded content in a path.
        if _json_size(result) + 32 <= limits.payload_bytes:
            return True
        result[collection].pop()
        result["partial"] = True
        result["payload_limited"] = True
        return False

    def omit(node, reason):
        result["partial"] = True
        token = (node, reason)
        if token not in omission_keys and len(omission_keys) < 16:
            omission_keys.add(token)
            include("omitted_frontier", {"node":asdict(node), "reason":reason})

    def wall_limited():
        return (clock() - start) * 1000 >= limits.wall_ms

    queue = [(root, (), frozenset({root}))]
    while queue:
        node, path, route = queue.pop(0)
        if wall_limited() or result["edges_examined"] >= limits.edges:
            omit(node, "wall_time" if wall_limited() else "edge_budget")
            continue
        cap = min(limits.width, limits.edges - result["edges_examined"])
        view = relations.page(query.product, query.cohort, node, direction=direction, snapshot=generation, limit=cap)
        if view["next"] is not None:
            omit(node, "fanout" if cap == limits.width else "edge_budget")
        for edge in view["edges"]:
            if wall_limited():
                omit(node, "wall_time")
                break
            result["edges_examined"] += 1
            peer = edge["source"] if direction == "in" else edge["target"]
            if not in_scope(peer) or edge["overlap"] != "shared":
                # Never identify an incompatible peer or disclose its citation.
                omit(node, "unresolved_scope")
                continue

            kind = edge["predicate"]
            if kind != "DEPENDS_ON" and inferred_enabled:
                # Association does not participate in dependency propagation.
                continue
            recorded = history.view(query.product, edge["edge"], query.cohort, at=query.effective_at,
                                    known=query.known_at, limit=8)
            applicable = recorded["applicable"]
            if (recorded["truncated"] or recorded["unknown"] or len(applicable) != 1
                    or applicable[0]["citation"] != edge["evidence"]):
                omit(node, "history_unverified")
                continue
            if result["evidence_bytes"] >= limits.evidence_bytes:
                omit(node, "evidence_budget")
                continue
            try:
                expected_size = evidence.byte_length(query.product, edge["evidence"])
                if result["evidence_bytes"] + expected_size > limits.evidence_bytes:
                    omit(node, "evidence_budget")
                    continue
                proof = evidence.passage(query.product, edge["evidence"], None, None)
            except (DamagedRevision, InvalidLocator, MissingRevision):
                omit(node, "exact_evidence_unavailable")
                continue
            if proof["reference"] != edge["evidence"] or not proof["raw"]:
                omit(node, "exact_evidence_unavailable")
                continue
            size = len(proof["raw"])
            if size != expected_size:
                omit(node, "exact_evidence_unavailable")
                continue
            result["evidence_bytes"] += size
            if wall_limited():
                omit(node, "wall_time")
                break
            receipt = {"edge":edge["edge"], "source":asdict(edge["source"]), "target":asdict(edge["target"]),
                       "predicate":kind, "reference":proof["reference"],
                       "assertion_revision":applicable[0]["revision"], "recorded_at":applicable[0]["recorded_at"]}
            if not inferred_enabled:
                if not include("direct_relations", {**receipt, "status":"evidence_backed_relation"
                    if kind == "DEPENDS_ON" else "recorded_relation_only"}):
                    omit(node, "payload")
                continue
            if peer in route:
                result["cycle"] = True
                omit(node, "cycle")
                continue
            hops = (*path, receipt)
            if not include("paths", {"node":asdict(peer), "length":len(hops), "hops":hops,
                                     "classification":"direct_dependency" if len(hops) == 1 else "downstream_candidate"
                                        if query.direction == "downstream" else "upstream_candidate"}):
                omit(node, "payload")
                continue
            if peer in seen:
                omit(peer, "alternate_frontier")
                continue
            seen.add(peer)
            if len(hops) == limits.depth:
                # Do not claim that a node at the configured depth is a leaf.
                omit(peer, "depth")
            else:
                queue.append((peer, hops, route | {peer}))

    if generation != relations.generation(query.product):
        return {"state":"stale", "refresh_required":True}
    while result["payload_bytes"] != _json_size(result):
        result["payload_bytes"] = _json_size(result)
    return result
