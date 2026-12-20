"""Exercise packet assembly through the installed private workspace owner."""
from base64 import b64decode, b64encode
import json
import sqlite3

if __package__:
    from .context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from .evidence_api import action as evidence
else:
    from context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view
    from evidence_api import action as evidence


def _source(workspace, caption, wording):
    result = evidence(workspace, "add_evidence", {"caption": caption, "replaces": None,
                      "bytes": b64encode(wording.encode("utf-8")).decode("ascii")})
    if result.get("state") != "added":
        raise PacketUnavailable("Fixture could not create a source.")
    return result["reference"]


def _quote(workspace, ref, permitted):
    if ref not in permitted:
        raise PacketUnavailable("A selected control is unavailable.")
    result = evidence(workspace, "read_evidence", {"reference": ref, "start_line": None, "end_line": None})
    if result.get("state") != "passage":
        raise PacketUnavailable("A selected control is unavailable.")
    return b64decode(result["passage"]["bytes"], validate=True).decode("utf-8", "strict")


def exercise(workspace):
    try:
        return _exercise(workspace)
    except (PacketUnavailable, PacketBudget, ValueError, KeyError, OSError, sqlite3.Error, TypeError):
        return {"state": "unavailable"}


def _exercise(workspace):
    renewal = "Apply the price change only at the next scheduled renewal.\r\n"
    seats = "Existing editors keep edit access. Guest comments must not add a paid seat.\r\n"
    a = _source(workspace, "Renewal control.md", renewal)
    b = _source(workspace, "Access control.md", seats)
    private = _source(workspace, "Unrelated invoice.md", "UNRELATED BILLING-8137.\r\n")
    permitted = frozenset({a, b})
    grants = frozenset({("renewal", a), ("seats", b)})
    scope = Scope("firline", "annual-consenting", "policy-r4", ("monthly", "annual-unconfirmed"))
    def line(ident, kind, wording, sources=(), cohort=scope.cohort):
        return Line(ident, scope.product, cohort, scope.revision, kind, wording, sources)
    rows = (
        line("renewal", "qualifier", _quote(workspace, a, permitted), (a,)),
        line("seats", "case", _quote(workspace, b, permitted), (b, b)),
        line("privacy", "case", "UNSELECTED BILLING", (private,)),
        line("renewal", "qualifier", "WRONG COHORT", (a,), "monthly"),
        line("notice", "open-question", "Notice requirements are still unresolved."),
        line("immediate", "rejected-alternative", "Charging before the scheduled renewal was rejected."),
    )
    required = ("renewal", "seats")
    optional = ("notice", "immediate", "privacy")
    packet = assemble(scope, required, optional, rows, grants, 4096)
    decoded = json.loads(packet)
    manifest = decoded["packet"]
    preview = markdown_view(packet)
    records = {row["id"]: row for row in manifest["records"]}
    mandatory_intact = (records["renewal"]["wording"] == renewal and records["seats"]["wording"] == seats)
    scopes = (manifest["scope"]["excluded"] == ["annual-unconfirmed", "monthly"]
              and set(records) == {"notice", "immediate", "renewal", "seats"}
              and records["seats"]["sources"] == [b])
    blocked = False
    try:
        assemble(scope, required, optional, rows, grants, 150)
    except PacketBudget:
        blocked = True
    return {"state": "context_packet_fixture", "unchanged": mandatory_intact, "scope": scopes,
            "deterministic": packet == assemble(scope, required[::-1], optional[::-1], rows[::-1], grants, 4096),
            "sensitive_excluded": all(value not in packet for value in (private.encode(), b"UNSELECTED", b"WRONG COHORT")),
            "atomic_budget": blocked, "digest": decoded["digest"],
            "markdown": preview}
