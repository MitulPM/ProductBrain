"""Disposable, stateless paired passages for the installed native smoke."""
from dataclasses import replace

if __package__:
    from .claim_conflict import Claim, Proof, compare_claims
    from .evidence_provenance import PassageKey
else:
    from claim_conflict import Claim, Proof, compare_claims
    from evidence_provenance import PassageKey

PRODUCT = "fixture-firline"
DRAFT_A = PassageKey("fixture-guest-a#text", 2, 2)
DRAFT_B = PassageKey("fixture-guest-b#text", 4, 4)
ENTERPRISE = PassageKey("fixture-guest-enterprise#text", 1, 1)
UNKNOWN = PassageKey("fixture-guest-unknown#text", 1, 1)
SAME = PassageKey("fixture-guest-same#text", 1, 1)
ORIGINALS = {
    ("record-enterprise", ENTERPRISE): ("Enterprise exception", "Enterprise guests cannot comment.\n"),
    ("record-unknown", UNKNOWN): ("Unscoped note", "Some guests cannot comment.\n"),
    ("record-same", SAME): ("Confirming observation", "Annual guests can comment.\n"),
    ("record-1", DRAFT_A): ("Signed rollout note", "# Guest access\r\nAnnual guests can comment.\r\n"),
    ("record-2", DRAFT_B): ("Follow-up observation", "# Rollout\nNotes\nAnnual pilot\nAnnual guests cannot comment.\n"),
}


def fixture():
    first = Claim(PRODUCT,"guest_comment","record-1",frozenset({"annual"}),
                  "2026-01-01T00:00:00Z","2026-02-01T00:00:00Z",
                  "2026-01-21T00:00:00Z","permission",True,DRAFT_A)
    second = replace(first,revision="record-2",polarity=False,passage=DRAFT_B)
    def verify(product, revision, key):
        if product == PRODUCT and (revision,key) in ORIGINALS:
            return Proof("approved_rule" if revision == first.revision else "observation","same-rollout-file")
        return None
    def compare(other=second, enabled=True):
        return compare_claims(PRODUCT,first,other,known_at="2026-02-01T00:00:00Z",verify=verify,enabled=enabled)
    originals = [
        {"revision": revision, "reference": handle.reference, "start_line":handle.first,
         "end_line":handle.last, "caption":caption, "text":"".join(text.splitlines(keepends=True)[handle.first-1:handle.last])}
        for (revision,handle),(caption,text) in ORIGINALS.items()
    ]
    return {"state":"claim_conflict_fixture","originals":originals,"scenarios":{
        "opposite":compare(), "disjoint":compare(replace(second,cohort=frozenset({"enterprise"}),revision="record-enterprise",passage=ENTERPRISE)),
        "unknown":compare(replace(second,cohort=None,revision="record-unknown",passage=UNKNOWN)),
        "same":compare(replace(second,polarity=True,revision="record-same",passage=SAME)), "fallback":compare(enabled=False),
        "denied":compare(replace(second,revision="denied-record")),
    }}
