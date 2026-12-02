"""Deterministic synthetic inputs for the PB-012 benchmark, inspired by Relay."""

import hashlib
import json
import random

from productbrain.relationships import endpoint_compatibility
from productbrain.store import validate
from productbrain.vocabulary import ENTITIES, PREDICATES

VERSION = 1
AREAS = ("approval", "connector", "onboarding", "delegation", "audit")
TYPES = ("objective", "decision", "assumption", "observation")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def generate(config):
    n, m, areas = (config[k] for k in ("entities", "relationships", "areas"))
    width, quarters, source_chars, frequency = (
        config[k] for k in ("edges_per_source", "quarters", "source_chars", "revision_every")
    )
    stress = config["topology"] == "adversarial"
    if (config["topology"] not in {"longitudinal", "adversarial"}
            or not 2 <= areas <= n // 12 or not 0 <= m <= n * (n // 2 - 1)
            or not 1 <= width <= 12 or not 1 <= quarters <= 40
            or not 150 <= source_chars <= 1200 or frequency < 1):
        raise ValueError("Invalid scale workload configuration")
    rng = random.Random(config["seed"])
    assert {"feature", *TYPES} <= {entry.id for entry in ENTITIES} and "DEPENDS_ON" in {entry.id for entry in PREDICATES}
    features = n - n // 8
    # Orient dependencies towards earlier capabilities. Reserve the final area's
    # feature group as a disconnected component and non-features as sparse records.
    groups = [list(range(a, features, areas)) for a in range(areas)]
    domains = [groups[(i % areas)] for i in range(features)]
    names = []
    kinds = []
    counts = {}
    for i in range(n):
        kind = "feature" if i < features else TYPES[(i - features) % len(TYPES)]
        kinds.append(kind)
        counts[kind] = counts.get(kind, 0) + 1
        area = AREAS[i % len(AREAS)]
        label = "Approval policy" if i % 97 == 0 else f"{area.title()} {kind} {i:05d}"
        if i % 101 == 0:
            label += " for finance operators, restricted workspaces and audited delegation"
        names.append(label)

    def predicate(i, j):
        if kinds[i] == "observation":
            return "MEASURES" if kinds[j] == "objective" else "SUPPORTS"
        if kinds[i] == kinds[j] == "decision":
            return "SUPERSEDES"
        return "DEPENDS_ON"

    def record(identity, nodes, edges, quarter, revision=0):
        year, month = 2022 + quarter // 4, 1 + (quarter % 4) * 3
        area = AREAS[nodes[0] % len(AREAS)]
        text = (f"Synthetic Relay-derived {area} notes. Revision {revision}. "
                "Finance operators require an approver. Other segments may differ. "
                "Evidence is provisional when the rollout decision is unresolved. ")
        text = (text + "Historical workflow, eligibility, and control observations. " * 24)[:source_chars]
        return validate({
            "id": identity, "title": f"{area.title()} record {identity}", "synthetic": True,
            "kind": "decision" if area == "approval" else "research",
            "date": None if quarter % 11 == 10 else f"{year}-{month:02d}-01",
            "text": text, "entities": {f"node-{i}": names[i] for i in sorted(set(nodes))},
            "edges": [{"from": f"node-{i}", "to": f"node-{j}", "type": predicate(i, j)} for i, j in edges],
        })

    records = []
    for i in range(0, n, 12):
        nodes = list(range(i, min(i + 12, n)))
        records.append(record(f"identity-{i}", nodes, [], i % quarters))
        if i // 12 % frequency == 0:
            records.append(record(f"identity-{i}", nodes, [], (i + 1) % quarters, 1))

    seen = set()
    # Construct a known chain and a connected component separated from the main hub.
    for group in groups:
        seen.update(zip(group[1:], group))
    # Connect only some research records, keeping an intentionally sparse tail.
    for i in range(features, n - 4, 4):
        if i + 3 < n:
            seen.update(((i + 3, i), (i + 3, i + 1), (i + 1, i + 2)))
            if i >= features + 4:
                seen.add((i + 1, i - 3))
    edges = sorted(seen)[:m]
    seen = set(edges)
    attempts = 0
    while len(edges) < m:
        attempts += 1
        if attempts > max(1000, 50 * m):
            raise ValueError("Relationship target exceeds available topology")
        i = rng.randrange(1, features)
        group = domains[i]
        if i % areas == areas - 1 or rng.random() < 0.75:
            j = rng.choice(group)
            if stress and i % areas != areas - 1 and rng.random() < 0.6:
                j = group[0]
        else:
            j = rng.randrange(features)
            if j % areas == areas - 1:
                continue
        a, b = max(i, j), min(i, j)
        edge = a, b
        if a != b and edge not in seen:
            seen.add(edge)
            edges.append(edge)
    for i in range(0, m, width):
        chunk = edges[i:i + width]
        nodes = [node for edge in chunk for node in edge]
        records.append(record(f"relationships-{i}", nodes, chunk, (i // width) % quarters))

    degrees = [0] * n
    predicates = {}
    for a, b in edges:
        kind = predicate(a, b)
        predicates[kind] = predicates.get(kind, 0) + 1
        if endpoint_compatibility(kind, kinds[a], kinds[b]).classification != "preferred":
            raise ValueError(f"Invalid synthetic relationship endpoints for {kind}")
        degrees[a] += 1
        degrees[b] += 1
    manifest = {
        "generator_version": VERSION, "configuration": config, "input_sha256": digest(records),
        "entities": n, "relationships": m, "intended_entity_types": counts,
        "logical_sources": len({r["id"] for r in records}), "source_versions": len(records),
        "source_content_bytes": sum(len(r["text"].encode()) for r in records),
        "predicates": predicates, "isolates": degrees.count(0), "max_degree": max(degrees),
    }
    return records, manifest
