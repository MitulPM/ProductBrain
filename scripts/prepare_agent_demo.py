"""Prepare a synthetic graph proposal by reading exactly three approved files."""

import argparse
import hashlib
import json
from pathlib import Path


def prepare(root):
    filenames = ("march.md", "april.md", "june.md")
    sources = []
    snapshots = {}
    for filename in filenames:
        path = root / filename
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular, non-symlink fixture: {filename}")
        with path.open("rb") as source:
            raw = source.read(8193)
        if len(raw) > 8192:
            raise ValueError(f"Fixture exceeds 8 KiB: {filename}")
        text = raw.decode("utf-8")
        lines = text.splitlines()
        label, _, effective = lines[1].partition(": ")
        if label != "Effective" or not effective:
            raise ValueError(f"Missing effective date in {filename}")
        source_id = path.stem
        snapshots[source_id] = lines
        sources.append({
            "id": source_id, "relative_path": filename, "sha256": hashlib.sha256(raw).hexdigest(),
            "content": text, "title": lines[0].removeprefix("# "), "effective_at": effective,
            "source_kind": "research" if source_id == "april" else "decision_record", "synthetic": True,
        })

    def evidence(source_id, line):
        return [{"source_id": source_id, "start_line": line, "end_line": line,
                 "quote": snapshots[source_id][line - 1]}]

    entities = [
        {"id": entity_id, "type": kind, "name": name, "evidence": evidence(source, line)}
        for entity_id, kind, name, source, line in (
            ("demo-login", "feature", "Social login", "march", 3),
            ("demo-march", "decision", "March login decision", "march", 3),
            ("demo-june", "decision", "June login decision", "june", 3),
            ("demo-solo", "observation", "Solo team password setup feedback", "april", 3),
            ("demo-regulated", "observation", "Regulated team password setup feedback", "april", 4),
        )
    ]
    relations = [
        {"id": "demo-support", "from_entity_id": "demo-solo", "to_entity_id": "demo-login",
         "type": "RELATES_TO", "epistemic_status": "inferred", "evidence": evidence("april", 3)},
        {"id": "demo-conflict", "from_entity_id": "demo-solo", "to_entity_id": "demo-regulated",
         "type": "CONTRADICTS", "epistemic_status": "source_explicit",
         "evidence": evidence("april", 3) + evidence("april", 4)},
        {"id": "demo-reversal", "from_entity_id": "demo-june", "to_entity_id": "demo-march",
         "type": "SUPERSEDES", "epistemic_status": "source_explicit", "effective_at": "2026-06-16", "evidence": evidence("june", 3)},
    ]
    claims = [
        {"id": "demo-claim-" + source, "subject_entity_id": entity,
         "statement": snapshots[source][line - 1], "epistemic_status": "source_reported",
         "evidence": evidence(source, line)}
        for source, entity, line in (("march", "demo-march", 3), ("april", "demo-solo", 3),
                                     ("june", "demo-june", 3))
    ]
    fingerprint = hashlib.sha256("".join(source["sha256"] for source in sources).encode()).hexdigest()
    return {"schema_version": "1.0", "proposal_id": "agent-demo-" + fingerprint[:20],
            "product_id": "fictional-workspace",
            "scope": {"root_label": "Synthetic onboarding records", "allowed_paths": list(filenames)},
            "sources": sources, "entities": entities, "claims": claims, "relations": relations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("approved_folder", type=Path)
    parser.add_argument("--forge", action="store_true", help="Generate an invalid span for a validation demo")
    args = parser.parse_args()
    try:
        proposal = prepare(args.approved_folder.resolve(strict=True))
    except (OSError, ValueError, IndexError) as error:
        parser.exit(1, f"{error}\n")
    if args.forge:
        proposal["relations"][0]["evidence"][0]["quote"] = "Unsupported evidence."
    print(json.dumps(proposal, indent=2))


if __name__ == "__main__":
    main()
