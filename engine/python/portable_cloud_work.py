"""PRB-077 local-only reviewed exchange for an unconnected worker.

Files are values. No I/O, network, providers, jobs, commands, or approval.
Checksums correlate bytes; they do not authenticate authors or grant authority.
"""
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
import json
import re
from uuid import uuid4

if __package__:
    from .history_clock import instant
    from .portable_handoff import PacketUnavailable, inspect
else:
    from history_clock import instant
    from portable_handoff import PacketUnavailable, inspect

PACKET_SCHEMA = "productbrain-cloud-work-v1"
RETURN_SCHEMA = "productbrain-cloud-return-v1"
ORIGIN = "owner-reviewed-local-projection"
REDACTIONS = (
    "workspace_paths","raw_workspace_data","internal_identifiers",
    "original_citations","unselected_records","credentials",
)
PACKET_LIMIT = 20 * 1024
RETURN_LIMIT = 16 * 1024
MAX_ROWS = 16
KEY = re.compile(r"[a-zA-Z0-9:_-]{1,96}\Z")
HANDLE = re.compile(r"[a-f0-9]{32}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
KINDS = frozenset({"case","qualifier","open-question","rejected-alternative"})
PRIVATE_PATTERN = re.compile(
    r"(?:\b[a-z][a-z0-9+.-]*://|(?<![\w:/])/(?!/)[^/\s][^\s]*|(?:^|[\s\"\x27\x60])//\S|\b[A-Za-z]:[\\/]"
    r"|(?:^|[\s\"'\x60])(?:~/|\.{1,2}/)[^\s]+|\\\\[^\s]+"
    r"|(?:\b(?:api[_ -]?key|secret|password|credential|token)\b\s*[:=]|\b(?:Bearer|Basic)\s+[A-Za-z0-9._~-]{8,}))",
    re.I,
)


class CloudWorkUnavailable(ValueError):
    """Exact reviewed scope/format was not established."""


def _reject():
    raise CloudWorkUnavailable("The exact portable work file is unavailable.")


def _wire(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


def _sha(value):
    return sha256(value).hexdigest()


def _is(value, pattern):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def _text(value, limit=2048):
    if not isinstance(value,str) or not value.strip() or "\0" in value:
        return False
    try:
        return len(value.encode("utf-8")) <= limit
    except UnicodeError:
        return False


def _moment(value):
    try:
        return instant(value)
    except (TypeError,ValueError):
        _reject()


def _parse(blob, limit, error=CloudWorkUnavailable):
    if not isinstance(blob,bytes) or not 1 <= len(blob)<=limit:
        raise error("The exact portable work file is unavailable.")
    try:
        parsed = json.loads(blob)
        if not isinstance(parsed,dict) or _wire(parsed) != blob:
            _reject()
        return parsed
    except (TypeError,ValueError,UnicodeError,RecursionError):
        raise error("The exact portable work file is unavailable.") from None


def _handoff(blob):
    try:
        return inspect(blob)
    except PacketUnavailable:
        _reject()


@dataclass(frozen=True, repr=False)
class ReviewedLine:
    """An owner-authorized standalone redacted rendering for one selected ID."""
    record_id: str
    text: str


@dataclass(frozen=True, repr=False)
class LocalReview:
    """Trusted owner review of this exact prior handoff and remote projection."""
    review_id: str
    handoff_digest: str
    reviewed_at: str
    question: str
    lines: tuple[ReviewedLine,...]


@dataclass(frozen=True, repr=False)
class Receipt:
    """Private: never serialize this into the worker file."""
    local_review_id: str
    local_handoff_digest: str
    packet_digest: str
    work: str
    expires_at: str
    alias_to_local_id: tuple[tuple[str,str],...]


@dataclass(frozen=True, repr=False)
class Prepared:
    worker_file: bytes
    local_receipt: Receipt


def _private_values(payload):
    packet = payload["context"]["packet"]
    scope, binding = packet["scope"], payload["binding"]
    values = set(scope["excluded"]) | {scope["product"],scope["cohort"],scope["revision"]}
    values.update(binding[key] for key in ("decision","decision_revision","authority_epoch","selection_revision","receipt","recipient_view"))
    for row in packet["records"]:
        values.add(row["id"])
        values.update(row["sources"])
    return tuple(values)


def _disclosable(text, private, limit=2048):
    if not _text(text,limit) or PRIVATE_PATTERN.search(text):
        return False
    # Trusted review still classifies semantic privacy. This mechanical
    # boundary also refuses emitting opaque local handles verbatim.
    return not any(re.search(r"(?<![\w:-])" + re.escape(value) + r"(?![\w:-])",text,re.I) for value in private)


def prepare(portable, review, *, now, expires_at, work=None):
    envelope = _handoff(portable)
    payload = envelope["payload"]
    binding = payload["binding"]
    now, expires_at = _moment(now), _moment(expires_at)
    if (not isinstance(review,LocalReview) or not _is(review.review_id,KEY)
            or review.handoff_digest != envelope["digest"] or binding["audience"] != "coding-agent"
            or not binding["created_at"] <= _moment(review.reviewed_at) <= now < expires_at <= binding["expires_at"]
            or not isinstance(review.lines,tuple) or not 1 <= len(review.lines)<=MAX_ROWS):
        _reject()
    work = uuid4().hex if work is None else work
    if not _is(work,HANDLE):
        _reject()
    records = {row["id"]:row for row in payload["context"]["packet"]["records"]}
    controls = frozenset(payload["selected"]["controls"])
    required = frozenset(payload["selected"]["required"]) | controls | {
        row["id"] for row in records.values() if row["kind"] == "qualifier"}
    private = (*_private_values(payload),review.review_id,envelope["digest"],payload["preview_digest"])
    if not _disclosable(review.question,private,768):
        _reject()

    reviewed = {}
    for row in review.lines:
        if (not isinstance(row,ReviewedLine) or not _is(row.record_id,KEY) or row.record_id not in records
                or row.record_id in reviewed or not _disclosable(row.text,private)):
            _reject()
        original = records[row.record_id]
        if (row.record_id in controls or original["kind"] == "qualifier") and row.text != original["wording"]:
            _reject()
        reviewed[row.record_id] = row.text
    if not required <= reviewed.keys():
        _reject()

    # Alphanumeric aliases scoped to this handoff, not original provider IDs.
    mapping = tuple((f"C{index+1:02}", ident) for index,ident in enumerate(sorted(reviewed)))
    packet = {"schema":PACKET_SCHEMA,"return_schema":RETURN_SCHEMA,"work":work,
              "issued_at":now,"expires_at":expires_at,"provenance":ORIGIN,
              "question":review.question,"redactions":list(REDACTIONS),"transfer_enabled":False,
              "records":[{"ref":alias,"kind":records[ident]["kind"],"protected":ident in controls,"text":reviewed[ident]}
                         for alias,ident in mapping]}
    digest = _sha(_wire(packet))
    worker = _wire({"packet":packet,"digest":digest})
    if len(worker)>PACKET_LIMIT:
        _reject()
    return Prepared(worker,Receipt(review.review_id,envelope["digest"],digest,work,expires_at,mapping))


def read_worker_file(blob):
    """A standalone reader needs only the reviewed file: no local metadata."""
    result = _parse(blob,PACKET_LIMIT)
    if set(result) != {"packet","digest"} or not isinstance(result["packet"],dict) or not _is(result["digest"],DIGEST):
        _reject()
    root = result["packet"]
    required = {"schema","return_schema","work","issued_at","expires_at","provenance",
                "question","redactions","transfer_enabled","records"}
    if (set(root) != required or root["schema"] != PACKET_SCHEMA or root["return_schema"] != RETURN_SCHEMA
            or not _is(root["work"],HANDLE) or root["provenance"] != ORIGIN
            or not _moment(root["issued_at"]) < _moment(root["expires_at"]) or root["transfer_enabled"] is not False
            or root["redactions"] != list(REDACTIONS) or not _disclosable(root["question"],(),768)
            or not isinstance(root["records"],list) or not 1 <= len(root["records"])<=MAX_ROWS
            or not compare_digest(result["digest"],_sha(_wire(root)))):
        _reject()
    for index,row in enumerate(root["records"]):
        if (not isinstance(row,dict) or set(row) != {"ref","kind","protected","text"}
                or row["ref"] != f"C{index+1:02}" or not isinstance(row["kind"],str) or row["kind"] not in KINDS
                or type(row["protected"]) is not bool or not _disclosable(row["text"],())):
            _reject()
    return result


def human_packet(blob):
    """Selectable plain snapshot when structured return processing is disabled."""
    data = read_worker_file(blob)["packet"]
    return ("Local inspected projection. Nothing sent.\n" + data["question"] + "\n" +
            "\n".join(row["ref"] + " · " + row["kind"] + ": " + row["text"] for row in data["records"])).encode("utf-8")


def review_return(blob, prepared, *, current_handoff, now, intake=True):
    """Inspect a structured return without recording, dispatch, or application."""
    unchanged = {"apply_allowed":False,"recorded":False,"trust":"unverified_return_text"}
    if type(intake) is not bool:
        _reject()
    if not intake:
        return {"state":"intake_disabled",**unchanged}
    if not isinstance(prepared,Prepared) or not isinstance(prepared.local_receipt,Receipt):
        _reject()
    packet = read_worker_file(prepared.worker_file)
    ticket = prepared.local_receipt
    data = packet["packet"]
    if (ticket.packet_digest != packet["digest"] or ticket.work != data["work"] or ticket.expires_at != data["expires_at"]
            or not _is(ticket.local_review_id,KEY) or not _is(ticket.local_handoff_digest,DIGEST)
            or not isinstance(ticket.alias_to_local_id,tuple)
            or any(not isinstance(entry,tuple) or len(entry) != 2 or not _is(entry[1],KEY)
                   for entry in ticket.alias_to_local_id)
            or tuple(alias for alias,_ in ticket.alias_to_local_id) != tuple(row["ref"] for row in data["records"])
            or tuple(ident for _,ident in ticket.alias_to_local_id) != tuple(sorted({ident for _,ident in ticket.alias_to_local_id}))):
        _reject()
    memory = dict(ticket.alias_to_local_id)
    returned = _parse(blob,RETURN_LIMIT)
    if (set(returned) != {"schema","work","packet_digest","observations"} or returned["schema"] != RETURN_SCHEMA
            or returned["work"] != ticket.work or returned["packet_digest"] != ticket.packet_digest
            or not isinstance(returned["observations"],list) or not 1 <= len(returned["observations"])<=MAX_ROWS):
        _reject()
    result = []
    seen = set()
    for row in returned["observations"]:
        if (not isinstance(row,dict) or set(row) != {"ref","text"} or not isinstance(row["ref"],str)
                or row["ref"] not in memory or row["ref"] in seen or not _text(row["text"])):
            _reject()
        seen.add(row["ref"])
        result.append({"record":memory[row["ref"]],"text":row["text"],"presentation":"inert-text"})
    now = _moment(now)
    if current_handoff is None:
        return {"state":"historical","reason":"binding_unavailable",**unchanged}
    active = _handoff(current_handoff)
    if (not _is(ticket.local_handoff_digest,DIGEST) or active["digest"] != ticket.local_handoff_digest
            or not {ident for _,ident in ticket.alias_to_local_id} <= {
                row["id"] for row in active["payload"]["context"]["packet"]["records"]}):
        return {"state":"historical","reason":"binding_changed",**unchanged}
    if not data["issued_at"] <= now < ticket.expires_at:
        return {"state":"historical","reason":"expiry_or_clock",**unchanged}
    return {"state":"pending_local_review","provenance":"manual_unverified_file","received_at":now,
            "observations":result,**unchanged}
