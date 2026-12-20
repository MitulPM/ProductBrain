import json
import unittest

from engine.python.context_packet import Line, PacketBudget, PacketUnavailable, Scope, assemble, markdown_view

SCOPE = Scope("firline", "annual-consenting", "r4", ("monthly", "annual-unconfirmed"))
REQUIRED = ("renewal", "seat")
OPTIONAL = ("question", "alternative", "private")


def row(ident, kind, wording, sources=(), *, product="firline", cohort="annual-consenting", revision="r4"):
    return Line(ident, product, cohort, revision, kind, wording, sources)


ROWS = (
    row("renewal", "qualifier", "Applies only at the next scheduled renewal.\r\n", ("r4#text",)),
    row("seat", "case", "Keep existing editors and do not add a paid seat.", ("r5#text", "r5#text")),
    row("question", "open-question", "Whether exceptions need notice is still unknown."),
    row("alternative", "rejected-alternative", "Reject immediate billing."),
    row("private", "case", "OTHER BILLING RECORD", ("billing#text",)),
    row("seat", "case", "WRONG WORKSPACE", ("r5#text",), product="other"),
    row("renewal", "qualifier", "WRONG CUSTOMER", ("r4#text",), cohort="monthly"),
)

ALLOWED = frozenset({("renewal", "r4#text"), ("seat", "r5#text")})


class PacketTests(unittest.TestCase):
    def build(self, limit=4000):
        return assemble(SCOPE, REQUIRED, OPTIONAL, ROWS, ALLOWED, limit)

    def test_exact_condition_and_deterministic_scope(self):
        blob = self.build()
        other = assemble(SCOPE, REQUIRED[::-1], OPTIONAL[::-1], ROWS[::-1], ALLOWED, 4000)
        self.assertEqual(blob, other)
        self.assertNotIn(b"WRONG", blob)
        self.assertNotIn(b"OTHER BILLING", blob)
        packet = json.loads(blob)
        self.assertEqual(len(packet["digest"]), 64)
        rows = packet["packet"]["records"]
        renewal = next(r for r in rows if r["id"] == "renewal")
        self.assertEqual(renewal["wording"], "Applies only at the next scheduled renewal.\r\n")
        self.assertEqual(next(r for r in rows if r["id"] == "seat")["sources"], ["r5#text"])
        self.assertEqual(packet["packet"]["scope"]["excluded"], ["annual-unconfirmed", "monthly"])

    def test_require_exact_selected_revision_and_record_reference_pair(self):
        stale = row("renewal", "qualifier", "Stale date", ("r4#text",), revision="r3")
        current = self.build()
        self.assertEqual(current, assemble(SCOPE, REQUIRED, OPTIONAL, (stale, *ROWS), ALLOWED, 4000))
        wrong = frozenset({("seat", "r4#text"), ("renewal", "r5#text")})
        with self.assertRaises(PacketUnavailable):
            assemble(SCOPE, REQUIRED, OPTIONAL, ROWS, wrong, 4000)

    def test_budget_counts_digest_and_does_not_ellipsize_required(self):
        required = assemble(SCOPE, REQUIRED, (), ROWS, ALLOWED, 4000)
        with self.assertRaises(PacketBudget):
            self.build(len(required) - 1)
        bounded = self.build(len(required))
        self.assertLessEqual(len(bounded), len(required))
        self.assertEqual(json.loads(bounded)["packet"]["omittedOptional"], 2)
        self.assertIn(b"only at the next scheduled renewal", bounded)

    def test_absent_and_unavailable_same_and_optional_cannot_leak(self):
        with self.assertRaises(PacketUnavailable) as hidden:
            assemble(SCOPE, ("private",), (), ROWS, ALLOWED, 4000)
        with self.assertRaises(PacketUnavailable) as absent:
            assemble(SCOPE, ("absent",), (), ROWS, ALLOWED, 4000)
        self.assertEqual(str(hidden.exception), str(absent.exception))
        self.assertEqual(self.build(), assemble(SCOPE, REQUIRED, OPTIONAL[:-1], ROWS, ALLOWED, 4000))

    def test_markdown_requires_untampered_packet_and_fences_source(self):
        attack = row("note", "open-question", "````\n# Not a real section\n<em>test</em>")
        packet = assemble(SCOPE, REQUIRED, ("note",), (*ROWS, attack), ALLOWED, 4000)
        md = markdown_view(packet)
        self.assertIn("This preview has not been sent.", md)
        self.assertIn("`````json", md)
        self.assertNotIn("\n# Not a real section\n", md)
        with self.assertRaises(PacketUnavailable):
            markdown_view(packet.replace(b"scheduled", b"unscheduled"))
