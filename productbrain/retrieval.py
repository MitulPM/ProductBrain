"""Offline ranking, bounded graph expansion, and evidence-only responses."""

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from math import sqrt
import re
from uuid import uuid4


MODES = ("keyword", "vector", "graph", "temporal_graph")
EVIDENCE_LIMIT = 6
ENCODER = "offline-concepts-v1"
STOP = set(
    "a an and are as at did do does for from had has how i in is it of on or "
    "our preparing so than that the their them there they to us was we were "
    "what when where which who why will with would context across during".split()
)
CONCEPTS = (
    "approve approved authorize authorized approval",
    "defer deferred postpone postponed deprioritize deprioritized",
    "invite invited invites invitation invitations",
    "authenticate authentication login signon signin",
    "experiment experiments trial pilot",
    "decision decisions decided decide",
    "launch launched ship shipped release released",
    "outcome outcomes result results observed observation observations",
    "onboard onboarding activation setup",
    "friction obstacle obstacles difficulty difficulties",
    "simple simpler simplicity simplify streamlined",
    "customer customers user users participant participants",
    "change changes changed evolution evolve evolving revised revises",
    "redesign redesigned improvement improvements",
    "inform informed motivate motivates motivated rationale",
    "cancel canceled cancelled cancellation",
    "reject rejected rejection",
)
CONCEPT_BY_TOKEN = {
    token: group.split()[0] for group in CONCEPTS for token in group.split()
}
DECISION_TERMS = {"cancel", "canceled", "cancelled", "cancellation", "approve",
                  "approved", "deprioritize", "deprioritized", "deferred",
                  "reject", "rejected", "rejection"}


def tokens(value):
    return [word for word in re.findall(r"[a-z0-9]+", value.lower()) if word not in STOP]


def encode(words):
    return Counter(CONCEPT_BY_TOKEN.get(word, word) for word in words)


def cosine(left, right):
    if not left or not right:
        return 0.0
    dot = sum(weight * right.get(term, 0) for term, weight in left.items())
    return dot / sqrt(sum(w*w for w in left.values()) * sum(w*w for w in right.values()))


def _source_words(row):
    return tokens(" ".join((row["title"], *row["entities"].values(), row["text"])))


def _citation(row):
    provenance = row.get("provenance", {})
    file_span = {key: provenance[key] for key in ("relative_path", "sha256", "start_line", "end_line")
                 if key in provenance}
    return {**file_span,
        "source_id": row["id"], "source_version_id": row["version_id"],
        "span_id": "text", "locator": "$.text",
    }


def _edge_record(edge, row):
    identity = json.dumps([row["version_id"], edge], sort_keys=True)
    return {
        **edge, "edge_id": sha256(identity.encode()).hexdigest(),
        "verification_status": "source_asserted",
        "evidence": _citation(row),
    }


def _decision_record(row):
    if row["kind"] != "decision":
        return False
    provenance = row.get("provenance")
    return not provenance or provenance.get("entity_type") == "decision" or any(
        edge["type"] == "SUPERSEDES" for edge in row["edges"]
    )


def _known_by(recorded_at, cutoff):
    if len(cutoff) == 10:
        return recorded_at[:10] <= cutoff
    return datetime.fromisoformat(recorded_at) <= datetime.fromisoformat(cutoff)


def _eligible(rows, mode, as_of, recorded_as_of):
    latest = {}
    effective_cutoff = as_of or datetime.now(timezone.utc).date().isoformat()
    for row in rows:
        if mode in {"temporal_graph", "semantic"}:
            if (row["date"] is None and as_of) or (row["date"] and row["date"] > effective_cutoff):
                continue
            if recorded_as_of and not _known_by(row["recorded_at"], recorded_as_of):
                continue
        if row["id"] not in latest or row["recorded_at"] >= latest[row["id"]]["recorded_at"]:
            latest[row["id"]] = row
    return list(latest.values())


def _graph_candidates(rows, ranked, question_words):
    by_entity = defaultdict(list)
    by_label = defaultdict(set)
    adjacency = defaultdict(set)
    for row in rows:
        for entity, label in row["entities"].items():
            by_entity[entity].append(row)
            by_label[tuple(tokens(label))].add(entity)
        for edge in row["edges"]:
            adjacency[edge["from"]].add(edge["to"])
            adjacency[edge["to"]].add(edge["from"])
    words = set(question_words)
    matched = {label: ids for label, ids in by_label.items() if label and set(label) <= words}
    ambiguous = [" ".join(label) for label, ids in matched.items() if len(ids) > 1]
    unresolved = {entity for ids in matched.values() if len(ids) > 1 for entity in ids}
    frontier = {next(iter(ids)) for ids in matched.values() if len(ids) == 1} - unresolved
    if not frontier and ranked:
        frontier = set(ranked[0][1]["entities"]) - unresolved
    scores = {}
    visited = set()
    for depth in range(3):
        for entity in sorted(frontier):
            for row in by_entity[entity]:
                scores.setdefault(row["id"], 0.19 / (depth + 1))
        visited.update(frontier)
        frontier = {neighbor for node in frontier for neighbor in adjacency[node]} - visited - unresolved
    return scores, sorted(ambiguous)


def respond(rows, question, mode="temporal_graph", as_of=None, recorded_as_of=None, *, semantic_rank=None):
    """Produce a self-contained evidence package from canonical, immutable rows."""
    if mode not in MODES and not (mode == "semantic" and semantic_rank):
        raise ValueError("Unknown retrieval mode")
    if not isinstance(question, str) or not question.strip() or len(question) > 600:
        raise ValueError("Question must contain 1–600 characters")
    if as_of and date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError("Effective cutoff must use YYYY-MM-DD")
    words = tokens(question)
    vector = encode(words)
    eligible = _eligible(rows, mode, as_of, recorded_as_of)
    semantic_scores, semantic_meta = semantic_rank(eligible, question) if mode == "semantic" else ({}, {})
    ranked = []
    for row in eligible:
        source_words = _source_words(row)
        if mode == "keyword":
            score = len(set(words) & set(source_words)) / max(1, len(set(words)))
        elif mode == "semantic":
            score = semantic_scores[row["version_id"]]
        else:
            score = cosine(vector, encode(source_words))
        ranked.append((score, row))
    ranked.sort(key=lambda item: (-item[0], item[1]["id"]))

    warnings = []
    if mode in {"graph", "temporal_graph"}:
        boosts, ambiguous = _graph_candidates(
            eligible, [(score, row) for score, row in ranked if score >= 0.12], words
        )
        warnings.extend(f"Ambiguous entity label: {label}" for label in ambiguous)
        ranked = [(score + boosts.get(row["id"], 0), row) for score, row in ranked]
        ranked.sort(key=lambda item: (-item[0], item[1]["id"]))
    if mode not in {"temporal_graph", "semantic"} and (as_of or recorded_as_of):
        warnings.append("This comparison mode does not apply temporal cutoffs.")

    superseded = {
        edge["to"] for row in eligible for edge in row["edges"]
        if edge["type"] == "SUPERSEDES" and row["date"] is not None
    }
    def lifecycle(row):
        if _decision_record(row):
            successor_ids = {
                edge["from"] for edge in row["edges"] if edge["type"] == "SUPERSEDES"
            }
            if superseded.intersection(successor_ids or row["entities"]):
                return "superseded"
        return row.get("state")

    evolution = bool(set(words) & {"change", "changes", "evolution", "evolve", "evolving"})
    current_decision = "current" in words and "decision" in vector
    if mode == "temporal_graph" and (evolution or current_decision):
        prioritized = []
        for score, row in ranked:
            active = lifecycle(row) != "superseded"
            preferred = (
                evolution and row["kind"] in {"strategy", "decision"}
                or current_decision and _decision_record(row) and active
            )
            prioritized.append((score + (0.24 if preferred and score >= 0.12 else 0), row))
        ranked = sorted(prioritized, key=lambda item: (-item[0], item[1]["id"]))

    chosen = [(score, row) for score, row in ranked if score >= 0.06][:EVIDENCE_LIMIT]
    selected = [row for _, row in chosen]
    evidence = [
        {**_citation(row), "title": row["title"], "kind": row["kind"],
         "synthetic": row["synthetic"], "quote": row["text"], "score": round(score, 5),
         "effective_at": row["date"], "recorded_at": row["recorded_at"],
         "assertion_id": f"{row['version_id']}#text", "state": lifecycle(row),
         "verification_status": "source_asserted"}
        for score, row in chosen
    ]
    entities = {}
    relationships = []
    for row in selected:
        for entity, label in row["entities"].items():
            record = entities.setdefault(entity, {
                "entity_id": entity, "label": label,
                "verification_status": "source_asserted", "evidence": [],
            })
            record["evidence"].append(_citation(row))
        relationships.extend(_edge_record(edge, row) for edge in row["edges"])
    contradictions = [
        edge for edge in relationships
        if edge["type"] == "CONTRADICTS" and edge["from"] in entities and edge["to"] in entities
        and len({
            ref["source_version_id"]
            for entity in (edge["from"], edge["to"])
            for ref in entities[entity]["evidence"]
        }) >= 2
    ]
    history = [
        {**_citation(row), "effective_at": row["date"], "recorded_at": row["recorded_at"],
         "state": lifecycle(row)}
        for row in sorted(selected, key=lambda row: (row["date"] is None, row["date"] or "", row["id"]))
    ]
    if any(row["date"] is None for row in selected):
        warnings.append("Some selected records have unknown effective dates.")
    decision_question = bool(set(words) & (DECISION_TERMS | {"decision", "decisions"})) and not evolution
    decision_actions = set(encode(DECISION_TERMS)) & vector.keys()
    subject_terms = set(vector) - decision_actions - {"decision", "current", "latest", "status"}
    decision_support = any(
        _decision_record(row)
        and (not decision_actions or decision_actions.intersection(encode(tokens(row["text"]))))
        and len(subject_terms.intersection(encode(
            _source_words(row) if row.get("provenance") else tokens(row["title"])
        ))) >= 2
        for row in selected
    )
    unknowns = []
    if not selected or (decision_question and not decision_support):
        status = "insufficient_evidence"
        answer = "The available evidence does not establish the requested decision or rationale."
        unknowns.append("Direct source evidence for the requested answer.")
    else:
        status = "conflicting_evidence" if contradictions and not evolution else "answered"
        intro = f"Evidence as of {as_of}." if as_of and mode == "temporal_graph" else "Relevant source evidence."
        if contradictions:
            intro += " The cited sources contain conflicting observations."
        answer_rows = sorted(selected, key=lambda row: (row["date"] is None, row["date"] or "")) if evolution else selected
        quotes = [
            f"[{row['version_id']}#text] {row['text']}"
            + (" (Superseded decision.)" if lifecycle(row) == "superseded" else "")
            for row in answer_rows
        ]
        answer = "\n\n".join([intro, *quotes])
    return {
        "schema_version": "1.0", "request_id": str(uuid4()), "question": question,
        "as_of": as_of, "recorded_as_of": recorded_as_of, "retrieval_mode": mode,
        "status": status, "answer": answer, "evidence": evidence, "entities": list(entities.values()),
        "relationships": relationships, "historical_changes": history,
        "conflicting_claims": contradictions, "unknowns": unknowns, "warnings": warnings,
        "retrieval_metadata": {"index_status": "snapshot", "selected_evidence_count": len(evidence),
                               "candidate_count": len(eligible), "encoder": ENCODER, **semantic_meta},
    }
