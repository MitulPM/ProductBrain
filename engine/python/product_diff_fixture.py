"""Fictional PRB-046 boundary fixture. Never route through production without marker gating."""
if __package__:
    from .product_diff import Case, Control, EvidenceRef, Snapshot, compare
else:
    from product_diff import Case, Control, EvidenceRef, Snapshot, compare

# Keep text at its source. Locators refer to exact lines below, not model summaries.
ORIGINALS = {
    "fixture-guest-policy#text": (
        "# Guest policy",
        "A new guest can read but cannot comment.",
        "An earlier invitation follows its existing access.",
        "Paid editors and workspace administrators keep their existing access.",
    ),
    "fixture-guest-proposal#text": (
        "# Guest proposal",
        "A new guest can comment. No editor seat is allocated.",
        "Earlier invites: no outcome was supplied.",
    ),
    "fixture-billing-control#text": (
        "# Billing safeguard",
        "Guest commenting must not add a paid seat.",
    ),
}


def exact_evidence(reference, start_line, end_line):
    """Return an exact fictional excerpt for fixtures only; no substitution."""
    try:
        handle = EvidenceRef(reference, start_line, end_line)
    except ValueError:
        return {"state": "unavailable"}
    lines = ORIGINALS.get(handle.reference)
    if lines is None or handle.end_line > len(lines):
        return {"state": "unavailable"}
    return {"state": "fixture_evidence", "reference": handle.reference,
            "start_line": handle.start_line, "end_line": handle.end_line,
            "text": "\n".join(lines[handle.start_line - 1:handle.end_line]) + "\n"}


def golden_diff(*, mode="semantic", revised=False):
    product, feature = "fixture-firline", "guest-commenting"
    guest_policy = EvidenceRef("fixture-guest-policy#text", 2, 2)
    earlier_policy = EvidenceRef("fixture-guest-policy#text", 3, 3)
    stable_roles = EvidenceRef("fixture-guest-policy#text", 4, 4)
    guest_proposal = EvidenceRef("fixture-guest-proposal#text", 2, 2)
    earlier_unknown = EvidenceRef("fixture-guest-proposal#text", 3, 3)
    no_seat = EvidenceRef("fixture-billing-control#text", 2, 2)

    def case(ident, label, qualifier, action, outcome, source, forbidden=()):
        return Case(ident, label, ident, qualifier, action, outcome, forbidden, (source,))

    guests = ("Must be invited after the policy change",)
    earlier = ("Invited before the policy change",)
    disallowed = ("add-paid-seat",)
    editor = case("paid-editors", "Paid editors", (), "Edit document", "Keep editing access", stable_roles)
    admin = case("admin", "Workspace admins", (), "Manage membership", "Keep admin access", stable_roles)
    base = Snapshot(product, feature, "base-1", "explicit-invitation-cohorts", True, (
        case("new-guests", "New guests", guests, "Open invitation", "Read without commenting", guest_policy, disallowed),
        case("earlier-invites", "Earlier invitations", earlier, "Open invitation", "Keep earlier access", earlier_policy, disallowed),
        editor, admin,
    ))
    proposal = Snapshot(product, feature, "proposal-3" if revised else "proposal-2", "explicit-invitation-cohorts", True, (
        case("new-guests", "New guests", guests, "Open invitation", "Comment without using a paid seat", guest_proposal, disallowed),
        case("earlier-invites", "Earlier invitations", earlier, "Open invitation",
             "Keep earlier access" if revised else None, earlier_policy if revised else earlier_unknown, disallowed),
        editor, admin,
    ))
    controls = (
        Control("no-seat", "Guest comments must not add a paid seat", ("new-guests",),
                product, feature, forbidden_effect="add-paid-seat", evidence=(no_seat,)),
        Control("edit-access", "Paid editors keep editing access", ("paid-editors",),
                product, feature, required_outcome=editor.outcome, evidence=(stable_roles,)),
    )
    return {**compare(base, proposal, controls, mode=mode), "fixture": True}


def signature_fixture():
    """Bounded, stateless smoke payload; reads only source literals above."""
    comparison = golden_diff()
    refreshed = golden_diff(revised=True)
    raw = golden_diff(mode="raw")
    originals = {}
    for snapshot in (comparison, refreshed):
        source_rows = [value for row in snapshot["rows"] for value in (row["before"], row["after"]) if value]
        for record in [*source_rows, *snapshot["controls"]]:
            for citation in record["evidence"]:
                handle = (citation["reference"], citation["start_line"], citation["end_line"])
                exact = exact_evidence(*handle)
                if exact["state"] != "fixture_evidence":
                    raise ValueError("The comparison fixture lost an original.")
                originals[handle] = {**exact, "caption": ORIGINALS[handle[0]][0].removeprefix("# ")}
    return {"state": "signature_fixture", "comparison": comparison, "refreshed": refreshed,
            "fixed_rows": raw["rows"], "originals": list(originals.values())}
