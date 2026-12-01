"""Internal immutable evidence references over caller-supplied source material."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from .temporal import Interval, Revision, historical_eligibility, select_revision


def fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@dataclass(frozen=True)
class FileOrigin:
    path: str | None
    start_line: int | None
    end_line: int | None


@dataclass(frozen=True)
class SourceRevision:
    source_id: str
    version_id: str
    content: bytes
    content_sha256: str | None = None
    stored_text: str | None = None
    origin: FileOrigin | None = None
    classification: str | None = None
    synthetic: bool | None = None
    historical: Revision | None = None

    def __post_init__(self):
        if not isinstance(self.content, bytes):
            raise ValueError("Source revision content must be immutable bytes")
        if self.historical and (self.historical.identity, self.historical.revision) != (
            self.source_id, self.version_id
        ):
            raise ValueError("Historical basis must identify this exact source revision")


@dataclass(frozen=True)
class Locator:
    kind: str
    start_line: int | None = None
    end_line: int | None = None


@dataclass(frozen=True)
class EvidenceReference:
    source_id: str
    version_id: str
    locator: Locator
    quote: str
    content_sha256: str | None = None
    origin: FileOrigin | None = None
    quote_sha256: str | None = None

    @property
    def evidence_id(self):
        if self.locator == Locator("$.text"):
            return f"{self.version_id}#text"
        identity = (self.source_id, self.version_id, self.locator.kind,
                    self.locator.start_line, self.locator.end_line)
        return "passage:" + fingerprint(json.dumps(identity, ensure_ascii=True,
                                                     separators=(",", ":")).encode("ascii"))


@dataclass(frozen=True)
class Resolution:
    status: str
    source_exists: bool = False
    integrity: str = "not_checked"
    locator_status: str = "not_checked"
    quotation: str = "not_checked"
    passage: str | None = None


def _origin(data):
    if any(key in data for key in ("relative_path", "start_line", "end_line")):
        return FileOrigin(data.get("relative_path"), data.get("start_line"), data.get("end_line"))
    return None


def legacy_reference(citation):
    """Adapt the existing citation projection without changing its IDs or quote."""
    if citation["span_id"] != "text" or citation["locator"] != "$.text":
        raise ValueError("Unsupported legacy locator")
    return EvidenceReference(citation["source_id"], citation["source_version_id"],
                             Locator("$.text"), citation["quote"],
                             content_sha256=citation.get("sha256"), origin=_origin(citation))


def legacy_revision(row):
    """Adapt an existing exact version row without treating a payload ID as a byte hash."""
    provenance = row.get("provenance", {})
    snapshot = provenance.get("snapshot", row["text"])
    return SourceRevision(row["id"], row["version_id"], snapshot.encode("utf-8"),
                          content_sha256=provenance.get("sha256"), stored_text=row["text"],
                          origin=_origin(provenance), classification=row.get("kind"),
                          synthetic=row.get("synthetic"))


def _lines(text, start, end):
    # Match v1 proposal validation in _check_evidence: one-based inclusive,
    # splitlines() removes terminators and the citation joins logical lines by LF.
    lines = text.splitlines()
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        return None
    return "\n".join(lines[start - 1:end])


def resolve(reference, revisions: Mapping[tuple[str, str], SourceRevision]):
    """Verify one exact citation. Never redirects or uses historical cutoffs."""
    key = (reference.source_id, reference.version_id)
    revision = revisions.get(key)
    if revision is None:
        return Resolution("missing_revision")
    if (revision.source_id, revision.version_id) != key:
        return Resolution("identity_mismatch")
    expected = tuple(value for value in (revision.content_sha256, reference.content_sha256)
                     if value is not None)
    if expected and set(expected) != {fingerprint(revision.content)}:
        return Resolution("integrity_failure", True, "mismatch")
    integrity = "verified" if expected else "unavailable"
    try:
        text = revision.content.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return Resolution("invalid_encoding", True, integrity)
    locator = reference.locator
    if locator.kind == "line_range":
        passage = _lines(text, locator.start_line, locator.end_line)
    elif locator.kind == "$.text":
        if locator != Locator("$.text") or reference.origin != revision.origin:
            return Resolution("invalid_locator", True, integrity, "invalid")
        passage = revision.stored_text
        if revision.origin is not None:
            origin = revision.origin
            if _lines(text, origin.start_line, origin.end_line) != passage or passage is None:
                return Resolution("invalid_locator", True, integrity, "invalid")
        elif passage != text:
            return Resolution("invalid_locator", True, integrity, "invalid")
    else:
        return Resolution("unsupported_locator", True, integrity, "unsupported")
    if passage is None:
        return Resolution("invalid_locator", True, integrity, "invalid")
    if (passage != reference.quote or
            reference.quote_sha256 is not None and reference.quote_sha256 != fingerprint(passage.encode("utf-8"))):
        return Resolution("quotation_mismatch", True, integrity, "verified", "mismatch")
    return Resolution("resolved", True, integrity, "verified", "exact", passage)


def evidence_eligibility(reference, revisions, view, *, domains=None):
    """Assess the referenced revision at a historical cutoff without redirecting."""
    if resolve(reference, revisions).status != "resolved":
        return "unresolved"
    basis = revisions[(reference.source_id, reference.version_id)].historical
    return "unknown" if basis is None else historical_eligibility(basis, view, domains=domains)


def select_source_revision(revisions, view, *, domains=None):
    """Select a historical revision separately from exact evidence resolution."""
    if not revisions:
        return "ineligible", None
    if len({item.source_id for item in revisions}) != 1:
        raise ValueError("Expected versions of a single logical source")
    if any(item.historical is None for item in revisions):
        return "unknown", None
    status, basis = select_revision([item.historical for item in revisions], view, domains=domains)
    return status, next((item for item in revisions if item.historical is basis), None) if basis else None


@dataclass(frozen=True)
class EvidenceLineage:
    """A declared relationship about evidence, never inferred from identity or bytes."""

    kind: str
    subject: EvidenceReference
    related: EvidenceReference
    basis: tuple[EvidenceReference, ...] = ()
    recorded_at: datetime | None = None
    effective: Interval | None = None
    uncertainty: str | None = None

    def __post_init__(self):
        if self.kind not in ("same_revision", "revision", "correction", "repeated",
                             "derived", "independent", "unknown"):
            raise ValueError("Unsupported lineage classification")
        subject = self.subject
        related = self.related
        if self.kind == "same_revision" and (subject.source_id, subject.version_id) != (
            related.source_id, related.version_id
        ):
            raise ValueError("Same-revision lineage requires the same immutable source revision")
        if self.kind in ("revision", "correction") and (
            subject.source_id != related.source_id or subject.version_id == related.version_id
        ):
            raise ValueError("Revision lineage requires two versions of one logical source")
        if self.kind not in ("same_revision", "unknown") and subject.evidence_id == related.evidence_id:
            raise ValueError("Declared lineage requires distinct evidence references")
        if self.kind in ("correction", "repeated", "derived", "independent") and not self.basis:
            raise ValueError("Declared lineage requires supporting evidence")
        if self.recorded_at is not None and (not isinstance(self.recorded_at, datetime)
                                             or self.recorded_at.utcoffset() is None):
            raise ValueError("Lineage receipt requires a timezone-aware timestamp")
