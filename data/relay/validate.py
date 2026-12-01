"""Validate frozen Relay source material and its evaluator-only records."""
import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
EXPECTED_EXCEPTIONS = {
    "undated": {"D068", "H012"},
    "late": {"D030", "D043", "H016", "H019"},
    "revisions": {"D042", "H018"},
}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(root):
    paths = sorted(p for p in root.rglob("*") if p.is_file())
    require(all(not p.is_symlink() for p in paths), "Unexpected symlink")
    return "".join(f"{digest(p)}  {p.relative_to(root).as_posix()}\n"
                   for p in paths if p.name != "MANIFEST.sha256")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate(root):
    require((root / "MANIFEST.sha256").read_text() == inventory(root), "Manifest differs")
    rows = read_json(root / "CATALOG.json")
    documents = {row["id"]: row for row in rows}
    require(len(documents) == len(rows), "Duplicate artifact ID")
    require(len({row["path"] for row in rows}) == len(rows), "Duplicate artifact path")
    require(Counter(row["split"] for row in rows) == {"development": 84, "holdout": 24}, "Split counts")
    exceptions = {key: set() for key in EXPECTED_EXCEPTIONS}
    lines = {}
    for ident, row in documents.items():
        split = row["split"]
        prefix = "D" if split == "development" else "H"
        require(re.fullmatch(prefix + r"[0-9]{3}", ident), f"{ident}: split ID")
        path = Path(row["path"])
        require(path.parent.as_posix() == f"{split}/sources" and path.suffix == ".md"
                and path.name.startswith(ident.lower() + "-"), f"{ident}: source path")
        lines[ident] = (root / path).read_text(encoding="utf-8").splitlines()
        require(lines[ident][2] == "Synthetic Relay scenario · fictional product and participants.", f"{ident}: label")
        require(lines[ident][4].startswith(f"Artifact {ident} · ")
                and lines[ident][4].endswith(row["effective"] or "unknown"), f"{ident}: metadata")
        text = "\n".join(lines[ident])
        require(not re.search(r'https?://|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|/home/|sk-[A-Za-z0-9]{16,}', text),
                f"{ident}: unexpected external identifier")
        known = date.fromisoformat(row["recorded"])
        if row["effective"] is None:
            exceptions["undated"].add(ident)
        else:
            effective = date.fromisoformat(row["effective"])
            require(effective <= known, f"{ident}: known before effective")
            if effective < known and not row["revision_of"]:
                exceptions["late"].add(ident)
        if previous := row["revision_of"]:
            original = documents[previous]
            require(original["split"] == split and original["source"] == row["source"] == previous
                    and original["effective"] == row["effective"] and original["recorded"] < row["recorded"],
                    f"{ident}: invalid revision chain")
            exceptions["revisions"].add(ident)
        else:
            require(row["source"] == ident, f"{ident}: unexpected logical source ID")
    require(exceptions == EXPECTED_EXCEPTIONS, "Temporal exceptions changed")
    require({(root / x["path"]).resolve() for x in rows}
            == {p.resolve() for p in root.glob("*/sources/*")}, "Unexpected source file")
    require(len({digest(root / row["path"]) for row in rows}) == len(rows), "Duplicate source bytes")

    span_count = 0
    def spans(items, split):
        nonlocal span_count
        require(bool(items), "Empty evidence")
        for span in items:
            ident = span["document"]
            row = documents[ident]
            pos = span["line"]
            require(row["split"] == split and row["path"] == span["path"], f"{ident}: cross-split evidence or path mismatch")
            require(1 <= pos <= len(lines[ident]) and bool(span["quote"])
                    and lines[ident][pos - 1] == span["quote"], f"{ident}: quoted line mismatch")
            span_count += 1

    for split, case_count in (("development", 12), ("holdout", 6)):
        ledger = read_json(root / split / "truth/ledger.json")
        nodes = {e["id"]: e for e in ledger["entities"]}
        require(len(nodes) == len(ledger["entities"]), f"{split}: duplicate entity")
        for entry in [*ledger["entities"], *ledger["adjudications"]]:
            spans(entry["evidence"], split)
        require({"same_scope_conflict", "different_scope", "unknown", "unsupported"} <=
                {e["kind"] for e in ledger["adjudications"]}, f"{split}: missing adjudication groups")
        seen_edges = set()
        for edge in ledger["relationships"]:
            start, end = edge["source"], edge["target"]
            identity = (start, edge["predicate"], end)
            require(start in nodes and end in nodes and start != end and identity not in seen_edges
                    and edge["direction"] == "source_to_target" and bool(edge["scope"]), f"Invalid edge {identity}")
            seen_edges.add(identity)
            spans(edge["evidence"], split)
            if edge["predicate"] == "supersedes":
                start_dates = [documents[x["document"]]["effective"] for x in nodes[start]["evidence"]]
                end_dates = [documents[x["document"]]["effective"] for x in nodes[end]["evidence"]]
                require(nodes[start]["kind"] == nodes[end]["kind"] == "decision"
                        and min(start_dates) > min(end_dates), f"Reversed supersession {identity}")
        for snap in ledger["snapshots"]:
            for ident in snap["present"] + snap["excluded"]:
                row = documents[ident]
                eligible = (row["effective"] is not None and row["effective"] <= snap["effective_as_of"]
                            and row["recorded"] <= snap["known_as_of"])
                require(row["split"] == split and eligible == (ident in snap["present"]),
                        f"{ident}: snapshot eligibility mismatch")
        cases = read_json(root / split / "evaluation/cases.json")
        require(len(cases) == len({c["id"] for c in cases}) == case_count, f"{split}: case identities")
        for case in cases:
            require(all(case[k] for k in ("user_objective", "acceptable", "forbidden", "uncertainty")), f"{case['id']}: incomplete")
            for key in ("effective_as_of", "known_as_of"):
                if case[key] is not None:
                    date.fromisoformat(case[key])
            spans(case["required_evidence"], split)
            for span in case["required_evidence"]:
                row = documents[span["document"]]
                require(case["effective_as_of"] is None or
                        (row["effective"] is not None and row["effective"] <= case["effective_as_of"]),
                        f"{case['id']}: evidence outside effective cutoff")
                require(case["known_as_of"] is None or row["recorded"] <= case["known_as_of"],
                        f"{case['id']}: evidence outside recorded cutoff")
        categories = Counter(r["category"] for r in rows if r["split"] == split)
        print(f"{split}: {sum(categories.values())} documents, {len(nodes)} entities, "
              f"{len(seen_edges)} directed edges, {len(ledger['snapshots'])} snapshots, {len(cases)} cases")
        print(json.dumps(categories, sort_keys=True))
    print(f"{span_count} exact evidence references verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=ROOT, type=Path, help="Validate a copied fixture directory")
    parser.add_argument("--print-manifest", action="store_true", help="Print deterministic inventory for review")
    args = parser.parse_args()
    if args.print_manifest:
        print(inventory(args.root), end="")
    else:
        validate(args.root)
