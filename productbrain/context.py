"""V4 evidence contract over the shared snapshot retrieval service."""

from collections import defaultdict
from typing import NotRequired, TypedDict


class ContextRequest(TypedDict):
    question: str
    mode: NotRequired[str]
    as_of: NotRequired[str]
    recorded_as_of: NotRequired[str]
    source_kind: NotRequired[str]
    source_version_ids: NotRequired[list[str]]


def evidence(store, request: ContextRequest):
    result = store.query(
        request.get("question"), request.get("mode", "temporal_graph"),
        request.get("as_of"), request.get("recorded_as_of"),
        source_kind=request.get("source_kind"), source_version_ids=request.get("source_version_ids"),
    )
    return with_paths(result)


def with_paths(result):
    """Trace paths using only relationships whose proof is in the selected scope."""
    outgoing = defaultdict(list)
    edges = result["relationships"]
    for edge in edges:
        outgoing[edge["from"]].append(edge)
    paths = []
    for edge in edges:
        if len(paths) >= 12:
            break
        paths.append([edge])
        for successor in outgoing[edge["to"]]:
            if len(paths) >= 12:
                break
            if successor["to"] != edge["from"]:
                paths.append([edge, successor])
    return {**result, "graph_paths": paths, "path_budget": {"hops": 2, "paths": 12},
            "omissions": ["Evidence and graph paths are bounded to the selected source scope."]}
