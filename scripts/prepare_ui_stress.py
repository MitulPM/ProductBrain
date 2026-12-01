"""Emit a synthetic 300-entity, 500-edge UI load fixture."""

import json


def records():
    for group in range(10):
        ids = [f"stress-{group:02d}-{index:02d}" for index in range(30)]
        pairs = [(index, (index + 1) % 30) for index in range(30)]
        pairs.extend((index, (index + 6) % 30) for index in range(20))
        for part in range(10):
            edges = [{"from": ids[a], "to": ids[b], "type": "RELATES_TO"}
                     for a, b in pairs[part * 5:part * 5 + 5]]
            labels = {key: key.replace("stress-", "Product topic ") for edge in edges
                      for key in (edge["from"], edge["to"])}
            yield {"id": f"stress-record-{group:02d}-{part:02d}",
                   "title": f"Synthetic product record {group + 1}.{part + 1}",
                   "text": "Synthetic product topic relationships for interface load verification.",
                   "kind": "decision" if part < 3 else "research",
                   "date": None if part == 0 else f"2026-{group + 1:02d}-{part + 1:02d}",
                   "synthetic": True, "entities": labels, "edges": edges}


if __name__ == "__main__":
    print(json.dumps(list(records()), indent=2))
