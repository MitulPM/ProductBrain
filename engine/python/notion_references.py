"""PRB-071. Offline exact references from authorized Notion fixture records.

No SDK, HTTP, credentials, traversal, or persistent store. Selected provider
metadata/text is inert; only reviewed direct block paths are in scope.
"""
from dataclasses import dataclass,replace
from hashlib import sha256
import json
import re

if __package__:
    from .connector_contract import (
        MAX_PAGE, Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord, Rejected, normalize_page,
    )
    from .evidence_store import _validate
else:
    from connector_contract import (
        MAX_PAGE, Binding, Grant, ProviderIdentity, ProviderPage, ProviderRecord, Rejected, normalize_page,
    )
    from evidence_store import _validate

ID = re.compile(r"[0-9a-f]{32}\Z")
HANDLE = re.compile(r"notion-[0-9a-f]{64}#text\Z")
REVISION = re.compile(r"[a-zA-Z0-9:_-]{1,120}\Z")
TEXT_BLOCKS = frozenset({"paragraph","heading_1","heading_2","heading_3","quote","bulleted_list_item","numbered_list_item"})
MAX_SEGMENTS, MAX_PART, MAX_BLOCK = 48, 2048, 8192
MAX_FIXTURE_ROWS = 128


class NotionUnavailable(ValueError):
    """Unknown, unapproved or inaccessible metadata must not be disclosed."""


def _fail():
    raise NotionUnavailable("This exact Notion reference is unavailable.")


def _id(key):
    return isinstance(key,str) and ID.fullmatch(key) is not None


def _time(value):
    return type(value) is int and 0 <= value <= (1<<63)-1


def _hash(value):
    return sha256(value).hexdigest()


def _wire(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf-8")


@dataclass(frozen=True, repr=False)
class SelectedPage:
    """Trusted owner selection. Only explicitly picked direct blocks."""
    binding: Binding
    grant_id: str
    generation: int
    page: str
    parent: str | None
    blocks: tuple[str,...]

    def __post_init__(self):
        if (not isinstance(self.binding,Binding) or not isinstance(self.binding.identity,ProviderIdentity)
                or self.binding.identity.provider != "notion"
                or not _id(self.page) or self.binding.identity.resource != self.page
                or self.parent is not None and (not _id(self.parent) or self.parent == self.page)
                or not isinstance(self.grant_id,str) or not self.grant_id
                or type(self.generation) is not int or self.generation < 0
                or not isinstance(self.blocks,tuple) or not 1 <= len(self.blocks) <= MAX_PAGE
                or not all(_id(block) and block != self.page for block in self.blocks) or len(set(self.blocks)) != len(self.blocks)):
            _fail()


@dataclass(frozen=True, repr=False)
class RecordedSnapshot:
    """Untrusted normalized fixture payload; keys use canonical hyphenless IDs."""
    identity: object
    page: str
    parent: str | None
    captured_at: int
    definition_revision: str
    blocks: tuple
    complete: bool

    def __post_init__(self):
        if (not _time(self.captured_at) or not isinstance(self.definition_revision,str)
                or not REVISION.fullmatch(self.definition_revision) or not isinstance(self.blocks,tuple)
                or len(self.blocks)>MAX_FIXTURE_ROWS or type(self.complete) is not bool):
            _fail()


def _authority(selection, grant, now):
    if (not isinstance(selection,SelectedPage) or not isinstance(grant,Grant)
            or grant.id != selection.grant_id or grant.generation != selection.generation
            or not isinstance(grant.fields,frozenset) or "passage" not in grant.fields):
        _fail()
    # Use PRB-066's same binding, expiry, field, and provider authority gate.
    try:
        normalize_page(selection.binding,grant,ProviderPage(selection.binding.identity,(),None,True),recorded_at=now)
    except Rejected:
        _fail()


def _identity(selection, block):
    identity = selection.binding.identity
    canonical = (selection.binding.workspace,selection.binding.product,identity.provider,
                 identity.account,identity.resource,selection.parent,block)
    return "np-" + _hash(_wire(canonical))


@dataclass(frozen=True, repr=False)
class Passage:
    source_id: str
    reference: str
    content_digest: str
    page: str
    block: str
    block_type: str
    source_revision: str
    ordinal: int
    observed_at: int | None
    captured_at: int
    recorded_at: int
    segments: tuple[str,...]
    raw: bytes

    def provider_record(self, binding):
        """Metadata-only PRB-066 event; exact text stays in the scoped resolver."""
        return ProviderRecord(self.source_id, self.reference[:-5], self.observed_at, (
            ("reference",self.reference),("content_digest",self.content_digest),("block_kind",self.block_type),
            ("content_type","text/plain; charset=utf-8"),
        ), identity=binding.identity)


@dataclass(frozen=True, repr=False)
class Capture:
    state: str
    captured_at: int | None = None
    definition_revision: str | None = None
    passages: tuple[Passage,...] = ()
    gaps: tuple[dict,...] = ()


def _reference(source, source_revision, block_kind, segments):
    return "notion-" + _hash(_wire((source,source_revision,block_kind,segments))) + "#text"


def _segments(block):
    values = block.get("segments")
    if not isinstance(values,tuple) or not 1 <= len(values)<=MAX_SEGMENTS:
        return None
    plain = []
    for segment in values:
        if not isinstance(segment,dict) or segment.get("type") != "text" or not isinstance(segment.get("plain_text"),str):
            # A mention/equation/embed cannot be silently omitted from an exact quote.
            return None
        try:
            raw = segment["plain_text"].encode("utf-8")
        except UnicodeError:
            return None
        if not 1 <= len(raw) <= MAX_PART or b"\0" in raw:
            return None
        plain.append(segment["plain_text"])
    if sum(len(value.encode("utf-8")) for value in plain)>MAX_BLOCK:
        return None
    return tuple(plain)


def capture(selection, grant, snapshot, *, now, paused=False):
    """No discovery or follow-up read. A single captured page is already given."""
    _authority(selection,grant,now)
    if type(paused) is not bool:
        _fail()
    if paused:
        return Capture("paused")
    if (not isinstance(snapshot,RecordedSnapshot) or snapshot.identity != selection.binding.identity
            or snapshot.page != selection.page or snapshot.parent != selection.parent
            or snapshot.captured_at > now):
        _fail()

    found = {}
    # Do not inspect type, title, body or nested metadata of unselected rows.
    allowed = set(selection.blocks)
    for row in snapshot.blocks:
        if isinstance(row,dict) and isinstance(row.get("id"),str) and row["id"] in allowed:
            found.setdefault(row["id"], []).append(row)
    stored, gaps = [], []
    ordinals = set()
    for block in selection.blocks:
        options = found.get(block,[])
        public = _identity(selection,block)
        if (not options or any(row.get("parent") != selection.page or row.get("page") != selection.page
                               or row.get("identity") != selection.binding.identity for row in options)):
            gaps.append({"selected":public,"reason":"selected_block_unavailable"})
            continue
        row = options[0]
        # Duplicate retries may carry different unrelated metadata. Compare
        # only the exact content/position fields we actually expose.
        fields = ("type","source_revision","source_edited_at","ordinal","segments","has_children")
        if any(any(other.get(key) != row.get(key) for key in fields) for other in options[1:]):
            gaps.append({"selected":public,"reason":"selected_block_unavailable"})
            continue
        kind, source_revision, ordinal = (row.get(key) for key in ("type","source_revision","ordinal"))
        if (not isinstance(kind,str) or kind not in TEXT_BLOCKS or not isinstance(source_revision,str)
                or not REVISION.fullmatch(source_revision) or type(ordinal) is not int or not 0 <= ordinal < 4096
                or type(row.get("has_children")) is not bool):
            gaps.append({"selected":public,"reason":"unsupported_block"})
            continue
        edited = row.get("source_edited_at")
        pieces = _segments(row)
        if pieces is None or edited is not None and (not _time(edited) or edited > snapshot.captured_at):
            gaps.append({"selected":public,"reason":"unsupported_block"})
            continue
        if ordinal in ordinals:
            # Ordering is not invented across an ambiguous provider snapshot.
            _fail()
        ordinals.add(ordinal)
        raw = "".join(pieces).encode("utf-8")
        stored.append(Passage(public,_reference(public,source_revision,kind,pieces),_hash(raw),selection.page,block,
                              kind,source_revision,ordinal,edited,snapshot.captured_at,now,pieces,raw))
        if row["has_children"]:
            # Never read, count, name or reveal any child metadata.
            gaps.append({"selected":public,"reason":"unavailable_nested_content"})
    if not snapshot.complete:
        gaps.append({"reason":"incomplete_page_snapshot"})
    ordered = sorted(stored,key=lambda item:item.ordinal)
    # Expose relative selected order only. Provider ordinal gaps would disclose
    # the position/count of unsupported or forbidden neighboring blocks.
    public_order = tuple(replace(item,ordinal=index) for index,item in enumerate(ordered))
    return Capture("partial" if gaps else "ready",snapshot.captured_at,snapshot.definition_revision,public_order,tuple(gaps))


def open_exact(selection, grant, retained, reference, *, now, start_line=None, end_line=None):
    """Open stored original bytes without a refresh, even while sync is paused."""
    _authority(selection,grant,now)
    if (not isinstance(retained,tuple) or len(retained)>512 or not isinstance(reference,str)
            or not HANDLE.fullmatch(reference)):
        _fail()
    allowed = set(selection.blocks)
    matches=[]
    for row in retained:
        if (isinstance(row,Passage) and row.reference == reference and row.block in allowed and row.page == selection.page
                and row.source_id == _identity(selection,row.block) and row.captured_at <= now and row.recorded_at <= now):
            matches.append(row)
    if not matches:
        _fail()
    selected = matches[0]
    if (any(row.raw != selected.raw or row.segments != selected.segments for row in matches[1:])
            or _hash(selected.raw) != selected.content_digest or not isinstance(selected.segments,tuple)
            or "".join(selected.segments).encode("utf-8") != selected.raw
            or _reference(selected.source_id,selected.source_revision,selected.block_type,selected.segments) != reference):
        _fail()
    try:
        ranges = _validate(selected.raw)
        if start_line is None and end_line is None:
            data = selected.raw
        elif type(start_line) is int and type(end_line) is int and 1 <= start_line <= end_line <= len(ranges):
            data = selected.raw[ranges[start_line-1][0]:ranges[end_line-1][1]]
        else:
            _fail()
    except (TypeError,ValueError,UnicodeError,IndexError):
        _fail()
    return {"reference":reference,"raw":data,"content_type":"text/plain; charset=utf-8"}
