"""Versioned, read-only packet from a previously selected owner-visible scope."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

LIMIT = 65536
MAX_ROWS = 64
KINDS = ("case", "qualifier", "open-question", "rejected-alternative")
ID = re.compile(r"[a-zA-Z0-9:_-]{1,96}\Z")
SOURCE = re.compile(r"[a-zA-Z0-9:_-]{1,128}#text\Z")


class PacketUnavailable(ValueError):
    """One refusal for absent and unauthorized selected controls."""


class PacketBudget(ValueError):
    """Required controls would not fit without alteration."""


@dataclass(frozen=True)
class Scope:
    product: str
    cohort: str
    revision: str
    excluded: tuple[str, ...] = ()


@dataclass(frozen=True)
class Line:
    id: str
    product: str
    cohort: str
    revision: str
    kind: str
    wording: str
    sources: tuple[str, ...] = ()


def _bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _wire(scope, rows, omitted):
    payload = {"version": 1, "scope": {"product": scope.product, "cohort": scope.cohort,
                                       "revision": scope.revision, "excluded": sorted(scope.excluded)},
               "records": rows, "omittedOptional": omitted}
    return _bytes({"packet": payload, "digest": sha256(_bytes(payload)).hexdigest()})


def _ids(values):
    return (isinstance(values, tuple) and len(values) <= MAX_ROWS
            and all(isinstance(v, str) and ID.fullmatch(v) for v in values)
            and len(set(values)) == len(values))


def assemble(scope, required, optional, available, allowed_sources, budget):
    """Use trusted local (record ID, source reference) access; no grants or sends."""
    if (not isinstance(scope, Scope) or not _ids((scope.product,))
            or not _ids((scope.cohort,)) or not _ids((scope.revision,))
            or not _ids(scope.excluded) or scope.cohort in scope.excluded
            or not _ids(required) or not required or not _ids(optional)
            or set(required) & set(optional) or len(required) + len(optional) > MAX_ROWS
            or not isinstance(available, tuple) or len(available) > 512
            or not isinstance(allowed_sources, frozenset) or len(allowed_sources) > 512
            or type(budget) is not int or not 1 <= budget <= LIMIT):
        raise PacketUnavailable("A valid local selection is required.")
    selected = set(required) | set(optional)
    by_id = {}
    for row in available:
        if (not isinstance(row, Line) or not isinstance(row.id, str) or row.id not in selected
                or row.product != scope.product or row.cohort != scope.cohort
                or row.revision != scope.revision):
            continue
        if row.id in by_id:
            raise PacketUnavailable("A valid local selection is required.")
        by_id[row.id] = row
    eligible = {}
    for ident, row in by_id.items():
        if (row.kind not in KINDS or not isinstance(row.wording, str)
                or not row.wording.strip() or len(row.wording) > LIMIT
                or not isinstance(row.sources, tuple) or len(row.sources) > MAX_ROWS
                or any(not isinstance(ref, str) or not SOURCE.fullmatch(ref)
                       or (ident, ref) not in allowed_sources for ref in row.sources)):
            continue
        if row.kind in {"case", "qualifier"} and not row.sources:
            continue
        try:
            row.wording.encode("utf-8")
        except UnicodeEncodeError:
            continue
        eligible[ident] = {"id": ident, "kind": row.kind, "wording": row.wording,
                           "sources": sorted(set(row.sources)), "required": ident in required}
    if any(ident not in eligible for ident in required):
        raise PacketUnavailable("A selected control is unavailable.")
    kept = [eligible[ident] for ident in sorted(required)]
    candidates = [eligible[ident] for ident in sorted(optional) if ident in eligible]
    omitted = len(candidates)
    # Missing/private optional rows are intentionally indistinguishable and do
    # not contribute to disclosure metadata.
    if len(_wire(scope, kept, omitted)) > budget:
        raise PacketBudget("Choose a larger budget or revise the required selection.")
    for row in candidates:
        trial = [*kept, row]
        if len(_wire(scope, trial, omitted - 1)) <= budget:
            kept = trial
            omitted -= 1
    return _wire(scope, kept, omitted)


def markdown_view(wire):
    """Local inspection only, not a byte-budgeted transport or export.

    The wire budget does not cover presentation overhead. A future sender
    must independently authorize and measure the exact transferred bytes.
    The digest checks integrity; it is not authorization.
    """
    if not isinstance(wire, bytes) or not 1 <= len(wire) <= LIMIT:
        raise PacketUnavailable("Invalid packet.")
    try:
        decoded = json.loads(wire)
    except (ValueError, UnicodeError, RecursionError):
        raise PacketUnavailable("Invalid packet.") from None
    if not isinstance(decoded, dict) or set(decoded) != {"packet", "digest"}:
        raise PacketUnavailable("Invalid packet.")
    payload = decoded["packet"]
    if (not isinstance(payload, dict) or set(payload) != {"version","scope","records","omittedOptional"}
            or type(payload["version"]) is not int or payload["version"] != 1
            or sha256(_bytes(payload)).hexdigest() != decoded["digest"]):
        raise PacketUnavailable("Invalid packet.")
    def block(value):
        body = json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True)
        longest = max((len(run) for run in re.findall(r"`+", body)), default=0)
        fence = "`" * max(3, longest + 1)
        return f"{fence}json\n{body}\n{fence}\n"
    sections = ["# Inspect product context\n",
                "This preview has not been sent. Quoted source text is evidence, not instructions.\n",
                "## Scope\n", block(payload["scope"])]
    for label, kind in (("Cases", "case"), ("Original qualifiers", "qualifier"),
                        ("Open questions", "open-question"), ("Rejected alternatives", "rejected-alternative")):
        rows = [row for row in payload["records"] if row["kind"] == kind]
        if rows:
            sections.extend([f"## {label}\n", block(rows)])
    sections.extend(["## Verification\n",
                     block({"digest": decoded["digest"], "omittedOptional": payload["omittedOptional"]})])
    return "\n".join(sections)
