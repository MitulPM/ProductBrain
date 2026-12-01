"""Exact source verification and historic eligibility are separate."""
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest

from productbrain import evidence as ev, proposals
from productbrain.retrieval import _citation
from productbrain.store import Store
from productbrain.temporal import OPEN, Interval, Revision, View

from test_proposals import bundle

RELAY = (Path(__file__).resolve().parents[1] /
         "data/relay/development/sources")
ALL = {"state": "universal"}


def instant(value):
    return datetime.fromisoformat(value + "T12:00:00+00:00")


def line_ref(source, start, end, quote):
    return ev.EvidenceReference(source.source_id, source.version_id,
                                ev.Locator("line_range", start, end), quote)


def index(*revisions):
    return {(item.source_id, item.version_id): item for item in revisions}


def relay_revision(source, version, effective, recorded, *, previous=None, scope=ALL):
    content = next(RELAY.glob(f"{version.lower()}-*.md")).read_bytes()
    interval = Interval("day", date.fromisoformat(effective), OPEN) if effective else Interval("day")
    basis = Revision("relay", source, version, interval, instant(recorded), scope,
                     "accepted", "source_document", previous)
    return ev.SourceRevision(source, version, content, ev.fingerprint(content),
                             synthetic=True, historical=basis)


class EvidenceTests(unittest.TestCase):
    def test_raw_utf8_and_line_quote_are_distinct(self):
        content = "Café\r\n\r\nCafe\u0301\nfinal\n".encode()
        source = ev.SourceRevision("report", "v1", content, ev.fingerprint(content))
        reference = line_ref(source, 1, 3, "Café\n\nCafe\u0301")
        reference = replace(reference, quote_sha256=ev.fingerprint(reference.quote.encode()))
        self.assertEqual(ev.resolve(reference, index(source)),
                         ev.Resolution("resolved", True, "verified", "verified", "exact", reference.quote))
        tampered = replace(source, content=content.replace(b"\r\n", b"\n"))
        self.assertEqual(ev.resolve(reference, index(tampered)).status, "integrity_failure")
        normalized = replace(reference, quote="Café\n\nCafé")
        self.assertEqual(ev.resolve(normalized, index(source)).status, "quotation_mismatch")
        self.assertEqual(ev.resolve(replace(reference, quote_sha256="bad"), index(source)).status,
                         "quotation_mismatch")
        invalid = replace(source, content=b"\xff", content_sha256=ev.fingerprint(b"\xff"))
        self.assertEqual(ev.resolve(reference, index(invalid)).status, "invalid_encoding")

    def test_duplicates_and_locator_failure_are_explicit(self):
        source = ev.SourceRevision("report", "v1", b"Same\n\nSame\n")
        first = line_ref(source, 1, 1, "Same")
        second = line_ref(source, 3, 3, "Same")
        self.assertNotEqual(first.evidence_id, second.evidence_id)
        for reference in (first, second):
            self.assertEqual(ev.resolve(reference, index(source)).integrity, "unavailable")
        for start, end in [(0, 1), (True, 1), (3, 2), (1, 4), (1, None)]:
            self.assertEqual(ev.resolve(line_ref(source, start, end, "Same"), index(source)).status,
                             "invalid_locator")
        self.assertEqual(ev.resolve(replace(first, locator=ev.Locator("css")), index(source)).status,
                         "unsupported_locator")
        self.assertEqual(ev.resolve(first, index(replace(source, version_id="v2"))).status, "missing_revision")
        self.assertEqual(ev.resolve(first, {("report", "v1"): replace(source, source_id="other")}).status,
                         "identity_mismatch")
        self.assertEqual(ev.resolve(replace(first, content_sha256="bad"), index(source)).status,
                         "integrity_failure")
        self.assertEqual(ev.resolve(replace(first, quote="invented"), index(source)).status,
                         "quotation_mismatch")

    def test_legacy_exact_citations_round_trip_without_rewriting_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "evidence.sqlite3")
            self.assertEqual(proposals.review(store, bundle())["status"], "ok")
            for row in store.history():
                citation = _citation(row) | {"quote": row["text"]}
                reference = ev.legacy_reference(citation)
                revision = ev.legacy_revision(store.source(row["version_id"]))
                self.assertEqual(reference.evidence_id, row["version_id"] + "#text")
                self.assertEqual(ev.resolve(reference, index(revision)).passage, row["text"])
                self.assertEqual(reference.source_id, row["id"])
                self.assertEqual(reference.origin.path, row["provenance"]["relative_path"])
                wrong = replace(reference, origin=replace(reference.origin, path="other.md"))
                self.assertEqual(ev.resolve(wrong, index(revision)).status, "invalid_locator")
        row = {"id": "legacy source", "version_id": "opaque-json-id", "text": "Exact\r\n"}
        reference = ev.legacy_reference(_citation(row) | {"quote": row["text"]})
        result = ev.resolve(reference, index(ev.legacy_revision(row)))
        self.assertEqual(result.passage, row["text"])
        self.assertEqual(result.integrity, "unavailable")

    def test_relay_revision_selection_never_redirects_original_citation(self):
        original = relay_revision("audit", "D041", "2024-10-07", "2024-10-07")
        corrected = relay_revision("audit", "D042", "2024-10-07", "2024-11-12", previous="D041")
        independent = relay_revision("incident-ledger", "D043", "2024-10-07", "2024-11-19")
        originals = [line_ref(item, 7, 7, item.content.decode().splitlines()[6])
                     for item in (original, corrected, independent)]
        revisions = index(original, corrected, independent)
        before = View("relay", date(2024, 10, 7), date(2024, 10, 31), ALL)
        after = replace(before, recorded_cutoff=date(2024, 11, 30))
        self.assertEqual(ev.select_source_revision([original, corrected], before), ("eligible", original))
        self.assertEqual(ev.select_source_revision([original, corrected], after), ("eligible", corrected))
        self.assertEqual(ev.evidence_eligibility(originals[1], revisions, before), "ineligible")
        self.assertEqual(ev.evidence_eligibility(originals[1], revisions, after), "eligible")
        self.assertIn("12 of 80", ev.resolve(originals[0], revisions).passage)
        self.assertIn("8 of 80", ev.resolve(originals[1], revisions).passage)
        self.assertIn("10 of the same 80", ev.resolve(originals[2], revisions).passage)
        fork = replace(corrected, version_id="fork", historical=replace(corrected.historical, revision="fork"))
        self.assertEqual(ev.select_source_revision([original, corrected, fork], after), ("ambiguous", None))
        lineage = ev.EvidenceLineage("correction", originals[1], originals[0], (originals[1],),
                                     corrected.historical.recorded_at, corrected.historical.effective)
        self.assertEqual(lineage.related.version_id, "D041")
        self.assertEqual(ev.EvidenceLineage("revision", originals[1], originals[0]).kind, "revision")
        self.assertEqual(ev.EvidenceLineage("independent", originals[2], originals[1], (originals[2],)).kind,
                         "independent")

    def test_relay_late_uncertain_and_segment_specific_evidence(self):
        restricted = {"state": "restricted", "include": {"customer_segment": ["operators"]}}
        source = relay_revision("interview", "D030", "2024-05-06", "2024-08-09", scope=restricted)
        ref = line_ref(source, 7, 7, source.content.decode().splitlines()[6])
        before = View("relay", date(2024, 5, 6), date(2024, 6, 1), restricted)
        after = replace(before, recorded_cutoff=date(2024, 8, 10))
        self.assertEqual(ev.resolve(ref, index(source)).status, "resolved")
        self.assertEqual(ev.evidence_eligibility(ref, index(source), before), "ineligible")
        self.assertEqual(ev.evidence_eligibility(ref, index(source), after), "eligible")
        self.assertEqual(ev.evidence_eligibility(ref, index(source), replace(after, scope=None)), "unknown")
        other = {"state": "restricted", "include": {"customer_segment": ["studio"]}}
        self.assertEqual(ev.evidence_eligibility(ref, index(source), replace(after, scope=other)), "unknown")
        self.assertEqual(ev.evidence_eligibility(ref, index(source), replace(after, scope=other),
                                                domains={"customer_segment": ["operators", "studio"]}),
                         "ineligible")
        undated = relay_revision("undated", "D068", None, "2025-04-09")
        note = line_ref(undated, 7, 7, undated.content.decode().splitlines()[6])
        self.assertEqual(ev.evidence_eligibility(note, index(undated),
                                                replace(after, recorded_cutoff=date(2025, 8, 1))), "unknown")
        self.assertEqual(ev.evidence_eligibility(ref, {}, before), "unresolved")

    def test_declared_lineage_does_not_guess_independence(self):
        a = relay_revision("support", "D022", "2024-05-27", "2024-05-27")
        b = relay_revision("retro", "D023", "2024-06-03", "2024-06-03")
        first = line_ref(a, 7, 7, a.content.decode().splitlines()[6])
        repeat = line_ref(b, 9, 9, b.content.decode().splitlines()[8])
        self.assertIn("R-17", first.quote)
        self.assertIn("R-17", repeat.quote)
        for kind in ("repeated", "derived", "independent"):
            with self.assertRaises(ValueError):
                ev.EvidenceLineage(kind, repeat, first)
        self.assertEqual(ev.EvidenceLineage("repeated", repeat, first, (repeat, first)).kind, "repeated")
        self.assertEqual(ev.EvidenceLineage("derived", repeat, first, (repeat, first)).kind, "derived")
        self.assertEqual(ev.EvidenceLineage("unknown", repeat, first).kind, "unknown")
        with self.assertRaises(ValueError):
            ev.EvidenceLineage("correction", repeat, first, (repeat,))
