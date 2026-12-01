"""Read-only view models over the canonical source history."""

import hashlib
import json
from collections import defaultdict, deque
from datetime import datetime, timezone

from .retrieval import _decision_record, _eligible, _known_by
from .store import validate_date


def temporal(filters):
    effective = filters.get("as_of") or None
    recorded = filters.get("recorded_as_of") or None
    validate_date(effective)
    validate_date(recorded)
    return effective, recorded


def reference(row):
    provenance = row.get("provenance", {})
    return {"version_id": row["version_id"], "title": row["title"], "span_id": "text",
            "effective_at": row["date"], "recorded_at": row["recorded_at"],
            "start_line": provenance.get("start_line"), "end_line": provenance.get("end_line")}


def timeline(store, filters):
    effective, recorded = temporal(filters)
    cutoff = effective or datetime.now(timezone.utc).date().isoformat()
    rows = store.history()
    current = _eligible(rows, "temporal_graph", effective, recorded)
    selected_versions = {row["id"]: row["version_id"] for row in current}
    superseded = {edge["to"] for row in current if row["date"] for edge in row["edges"]
                  if edge["type"] == "SUPERSEDES"}
    related = defaultdict(list)
    for row in current:
        for edge in row["edges"]:
            if edge["type"] not in {"CONTRADICTS", "SUPPORTS", "SUPERSEDES"}:
                continue
            item = {"edge": edge, "source": reference(row), "entities": row["entities"]}
            for endpoint in {edge["from"], edge["to"]}:
                related[endpoint].append(item)
    events = []
    for row in rows:
        if (row["date"] and row["date"] > cutoff) or (recorded and not _known_by(row["recorded_at"], recorded)):
            continue
        if not (_decision_record(row) or row.get("state")):
            continue
        successors = {edge["from"] for edge in row["edges"] if edge["type"] == "SUPERSEDES"}
        subjects = successors or row["entities"].keys()
        picked_version = selected_versions.get(row["id"])
        if picked_version and picked_version != row["version_id"]:
            lifecycle = "previous"
        elif not row["date"]:
            lifecycle = "unknown"
        else:
            lifecycle = "superseded" if superseded.intersection(subjects) else "current"
        seen = set()
        connections = []
        for subject in sorted(subjects):
            for item in related[subject]:
                identity = (item["source"]["version_id"], item["edge"]["from"],
                            item["edge"]["to"], item["edge"]["type"])
                if identity not in seen:
                    connections.append(item)
                    seen.add(identity)
        events.append({key: row[key] for key in ("id", "version_id", "title", "kind", "date",
                      "recorded_at", "synthetic", "edges", "entities")} |
                      {"lifecycle": lifecycle, "state": row.get("state"), "source_refs": [reference(row)],
                       "related": connections})
    return {"events": sorted(events, key=lambda item: (item["date"] or "9999", item["version_id"]))}


def bounded_int(filters, key, default, minimum, maximum):
    value = int(filters.get(key, default))
    if not minimum <= value <= maximum:
        raise ValueError(f"{key} must be between {minimum} and {maximum}")
    return value


def graph(store, filters):
    effective, recorded = temporal(filters)
    limit = bounded_int(filters, "limit", 24, 1, 100)
    offset = bounded_int(filters, "offset", 0, 0, 100_000)
    hops = bounded_int(filters, "hops", 1, 1, 3)
    focus = filters.get("focus", "")
    query = filters.get("q", "").strip().casefold()
    kind = filters.get("type", "")
    relationship = filters.get("relationship", "")
    state = filters.get("status", "")
    if any(len(value) > 200 for value in (focus, query, kind, relationship, state)):
        raise ValueError("Graph filters must be at most 200 characters")
    nodes = {}
    edges = {}
    for row in _eligible(store.history(), "temporal_graph", effective, recorded):
        ref = reference(row)
        provenance = row.get("provenance", {})
        for node_id, label in row["entities"].items():
            item = nodes.setdefault(node_id, {"id": node_id, "label": label, "type": "entity",
                                              "review_status": "source asserted", "source_refs": []})
            if provenance.get("entity_type"):
                item["type"] = provenance["entity_type"]
                item["review_status"] = "accepted"
            item["source_refs"].append(ref)
        relations = [(edge, "source asserted") for edge in row["edges"]]
        if provenance.get("epistemic_status") == "inferred" and provenance.get("relation"):
            relations.append((provenance["relation"], "inferred"))
        for edge, epistemic in relations:
            key = edge["from"], edge["to"], edge["type"], epistemic
            identity = hashlib.sha256(json.dumps(key).encode()).hexdigest()
            item = edges.setdefault(key, {"id": identity, "source_id": key[0], "target_id": key[1],
                                          "type": key[2], "review_status": key[3], "evidence_refs": []})
            item["evidence_refs"].append(ref)

    facets = {
        "types": sorted({node["type"] for node in nodes.values()}),
        "relationships": sorted({edge["type"] for edge in edges.values()}),
        "statuses": sorted({edge["review_status"] for edge in edges.values()}),
    }
    if kind:
        nodes = {key: value for key, value in nodes.items() if value["type"] == kind}
    candidates = [edge for edge in edges.values()
                  if edge["source_id"] in nodes and edge["target_id"] in nodes
                  and (not relationship or edge["type"] == relationship)
                  and (not state or edge["review_status"] == state)]
    if relationship or state:
        incident = {key for edge in candidates for key in (edge["source_id"], edge["target_id"])}
        nodes = {key: value for key, value in nodes.items() if key in incident}
    if query and not focus:
        nodes = {key: value for key, value in nodes.items()
                 if query in value["label"].casefold() or query in key.casefold()}
    adjacency = defaultdict(set)
    candidates = [edge for edge in candidates if edge["source_id"] in nodes and edge["target_id"] in nodes]
    for edge in candidates:
        a, b = edge["source_id"], edge["target_id"]
        adjacency[a].add(b)
        adjacency[b].add(a)

    order = sorted(nodes, key=lambda key: (-len(adjacency[key]), nodes[key]["label"].casefold(), key))
    visited = set()
    components = []
    for key in order:
        if key in visited:
            continue
        component = {key}
        queue = deque([key])
        while queue:
            fresh = adjacency[queue.popleft()] - component
            component.update(fresh)
            queue.extend(sorted(fresh))
        visited.update(component)
        components.append({"id": key, "label": nodes[key]["label"], "count": len(component), "focus_id": key, "node_ids": sorted(component)})

    if focus:
        reached = {focus} if focus in nodes else set()
        frontier = reached.copy()
        for _ in range(hops):
            frontier = {neighbor for key in frontier for neighbor in adjacency[key]} - reached
            reached.update(frontier)
        order = ([focus] if focus in reached else []) + [key for key in order if key in reached and key != focus]
        candidates = [edge for edge in candidates if edge["source_id"] in reached and edge["target_id"] in reached]

    page = order[offset:offset + limit]
    visible = set(page)
    return {
        "nodes": [nodes[key] for key in page], "edges": [
            edge for edge in candidates if edge["source_id"] in visible and edge["target_id"] in visible
        ], "total_nodes": len(order), "total_edges": len(candidates), "components": components,
        "has_more": offset + limit < len(order), "applied_filters": filters, "facets": facets,
    }
