"""Immutable local handoff envelope over the established context packet.

This is canonical serialization and local matching, not authentication,
approval, provider execution, export, or a permission check substitute.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
from hmac import compare_digest
import json
import re

if __package__:
    from .context_packet import ID, KINDS, MAX_ROWS, SOURCE, Line, PacketBudget, PacketUnavailable, Scope, assemble
    from .history_clock import instant
else:
    from context_packet import ID, KINDS, MAX_ROWS, SOURCE, Line, PacketBudget, PacketUnavailable, Scope, assemble
    from history_clock import instant

SCHEMA = "productbrain-portable-handoff-v2"
AUDIENCES = ("coding-agent","engineering","design","qa","investor","support","leadership","marketing")
REVIEWED_PUBLIC = frozenset({"investor","support","marketing"})
MAX_WIRE = 128 * 1024
HEX_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
LABELS = {"case":"Behavior", "qualifier":"Qualifier", "open-question":"Open question",
          "rejected-alternative":"Rejected alternative"}


def _id(value):
    return isinstance(value,str) and ID.fullmatch(value) is not None


def _ids(values):
    return (isinstance(values,tuple) and len(values)<=MAX_ROWS and all(_id(value) for value in values)
            and len(set(values)) == len(values))


@dataclass(frozen=True)
class Selection:
    required: tuple[str,...]
    optional: tuple[str,...]
    controls: tuple[str,...]

    def __post_init__(self):
        if (not all(_ids(items) for items in (self.required,self.optional,self.controls)) or not self.required
                or not self.controls or not set(self.controls) <= set(self.required)
                or set(self.required) & set(self.optional)):
            raise PacketUnavailable("A valid explicit selection with required controls is needed.")


@dataclass(frozen=True)
class Binding:
    decision: str
    decision_revision: str
    audience: str
    template_revision: str
    authority_epoch: str
    selection_revision: str
    receipt: str
    receipt_recorded_at: str
    created_at: str
    expires_at: str
    recipient_view: str = "local-only"

    def __post_init__(self):
        if (not all(_id(item) for item in (self.decision,self.decision_revision,self.template_revision,
                                         self.authority_epoch,self.selection_revision,self.receipt,self.recipient_view))
                or self.audience not in AUDIENCES):
            raise PacketUnavailable("An exact local handoff identity and audience are required.")
        try:
            received, created, expires = map(instant,(self.receipt_recorded_at,self.created_at,self.expires_at))
        except (ValueError,TypeError):
            raise PacketUnavailable("Use canonical UTC dates for a portable handoff.") from None
        if not received <= created < expires:
            raise PacketUnavailable("The receipt and preview lifetime do not agree.")


def _wire(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")


def _digest(raw):
    return sha256(raw).hexdigest()


def _match(expected, actual):
    return isinstance(actual,str) and HEX_DIGEST.fullmatch(actual) is not None and compare_digest(expected,actual)


def _scope(raw):
    if not isinstance(raw,dict) or set(raw) != {"product","cohort","revision","excluded"}:
        raise PacketUnavailable("Invalid packet scope.")
    product, cohort, revision, excluded = (raw[k] for k in ("product","cohort","revision","excluded"))
    if not isinstance(excluded,list) or not _ids(tuple(excluded)) or not all(_id(v) for v in (product,cohort,revision)) \
            or cohort in excluded or excluded != sorted(excluded):
        raise PacketUnavailable("Invalid packet scope.")
    return raw


def _validate_context(context):
    if not isinstance(context,dict) or set(context) != {"packet","digest"}:
        raise PacketUnavailable("Invalid selected context.")
    packet = context["packet"]
    if (not isinstance(packet,dict) or set(packet) != {"version","scope","records","omittedOptional"}
            or type(packet["version"]) is not int or packet["version"] != 1
            or type(packet["omittedOptional"]) is not int or not 0 <= packet["omittedOptional"] <= MAX_ROWS
            or not _match(_digest(_wire(packet)),context["digest"])):
        raise PacketUnavailable("Invalid selected context.")
    _scope(packet["scope"])
    rows = packet["records"]
    if not isinstance(rows,list) or not 1 <= len(rows) <= MAX_ROWS:
        raise PacketUnavailable("Invalid selected records.")
    for row in rows:
        if (not isinstance(row,dict) or set(row) != {"id","kind","wording","sources","required"}
                or not _id(row["id"]) or row["kind"] not in KINDS
                or not isinstance(row["wording"],str) or not row["wording"].strip()
                or type(row["required"]) is not bool or not isinstance(row["sources"],list)
                or len(row["sources"]) > MAX_ROWS
                or any(not isinstance(src,str) or not SOURCE.fullmatch(src) for src in row["sources"])
                or row["sources"] != sorted(set(row["sources"]))
                or (row["kind"] in {"case","qualifier"} and not row["sources"])):
            raise PacketUnavailable("Invalid selected record.")
    if not _ids(tuple(row["id"] for row in rows)):
        raise PacketUnavailable("Invalid selected records.")
    return packet


def _preview(packet, audience, controls):
    labels = set(controls)
    if audience in REVIEWED_PUBLIC:
        # Deliberate allowlist projection. Never serialize local receipt,
        # record IDs, evidence handles or product/customer scope with this text.
        exposed = {"audience":audience,"records":[{
            "kind": LABELS[row["kind"]], "text": row["wording"], "protected":row["id"] in labels,
        } for row in packet["records"]]}
    else:
        exposed = {"audience":audience,"scope":packet["scope"],"records":[{
            **row, "protected":row["id"] in labels,
        } for row in packet["records"]],"omittedOptional":packet["omittedOptional"]}
    return _wire(exposed)


def prepare(scope, selection, binding, records, allowed_sources, *, read_source, public_records=None, budget=MAX_WIRE):
    """Prepare a private envelope; public wording is explicitly reviewed input.

    The trusted caller determines scope, critical record selection, source
    permissions, exact source resolver and reviewed public wording. No
    unrestricted text is automatically suitable for public use.
    """
    if (not isinstance(scope,Scope) or not isinstance(selection,Selection) or not isinstance(binding,Binding)
            or not isinstance(records,tuple) or not callable(read_source) or type(budget) is not int or not 1 <= budget <= MAX_WIRE):
        raise PacketUnavailable("A valid local handoff selection is required.")
    nested = json.loads(assemble(scope,selection.required,selection.optional,records,allowed_sources,65536))
    original = _validate_context(nested)
    if any(row["id"] in selection.controls and row["kind"] not in {"case","qualifier"} for row in original["records"]):
        raise PacketUnavailable("Protected controls require scoped source-backed behavior or qualifiers.")
    if binding.audience in REVIEWED_PUBLIC:
        if not isinstance(public_records,tuple):
            raise PacketUnavailable("No reviewed wording is available for this audience.")
        # The public adapter provides only explicitly approved lines in narrow
        # scope. Redaction is never allowed to reword a mandatory protection.
        source_rows = {row["id"]:row for row in original["records"]}
        retained = set(source_rows)
        visible_optional = tuple(ident for ident in selection.optional if ident in retained)
        nested = json.loads(assemble(scope,selection.required,visible_optional,public_records,allowed_sources,65536))
        filtered = _validate_context(nested)
        public_rows = {row["id"]:row for row in filtered["records"]}
        if any(row["kind"] == "qualifier" and ident not in public_rows for ident,row in source_rows.items()):
            raise PacketUnavailable("Reviewed wording cannot preserve the exact protections.")
        for ident,row in public_rows.items():
            old = source_rows[ident]
            if (row["kind"] != old["kind"]
                    or row["sources"] != old["sources"]
                    or ((ident in selection.controls or old["kind"] == "qualifier") and row["wording"] != old["wording"])):
                raise PacketUnavailable("Reviewed wording cannot preserve the exact protections.")
        packet = filtered
    else:
        if public_records is not None:
            raise PacketUnavailable("Public wording cannot replace an internal selection.")
        packet = original
    for row in packet["records"]:
        exact_wording = False
        for reference in row["sources"]:
            # Context assembly already checked the scoped (record, reference)
            # grant before the exact resolver receives any source handle.
            try:
                source = read_source(scope,row["id"],reference)
            except (KeyError,LookupError,ValueError,OSError):
                raise PacketUnavailable("A selected citation is unavailable.") from None
            if (not isinstance(source,dict) or source.get("reference") != reference
                    or not isinstance(source.get("raw"),bytes) or not 1 <= len(source["raw"]) <= MAX_WIRE):
                raise PacketUnavailable("A selected citation is unavailable.")
            exact_wording |= row["wording"].encode("utf-8") == source["raw"]
        if (row["kind"] == "qualifier" or row["id"] in selection.controls) and not exact_wording:
            raise PacketUnavailable("The exact protected wording is not supported by its cited bytes.")
    compact = _preview(packet,binding.audience,selection.controls)
    payload = {"schema":SCHEMA,"binding":asdict(binding),"selected":{
        "required":sorted(row["id"] for row in packet["records"] if row["required"]),
        "optional":sorted(row["id"] for row in packet["records"] if not row["required"]),
        "controls":sorted(selection.controls),
    },"context":nested,"preview_digest":_digest(compact),"transfer_allowed":False}
    exact = _wire({"payload":payload,"digest":_digest(_wire(payload))})
    if len(exact)>budget:
        raise PacketBudget("The required handoff cannot fit the local budget.")
    return exact


def inspect(blob):
    """Parse exact local bytes. Integrity never proves identity or provenance."""
    if not isinstance(blob,bytes) or not 1 <= len(blob) <= MAX_WIRE:
        raise PacketUnavailable("Invalid handoff bytes.")
    try:
        envelope = json.loads(blob)
        if (not isinstance(envelope,dict) or set(envelope) != {"payload","digest"} or _wire(envelope) != blob
                or not _match(_digest(_wire(envelope["payload"])),envelope["digest"])):
            raise PacketUnavailable("Invalid handoff bytes.")
        payload = envelope["payload"]
        if (not isinstance(payload,dict) or set(payload) != {"schema","binding","selected","context","preview_digest","transfer_allowed"}
                or payload["schema"] != SCHEMA or payload["transfer_allowed"] is not False):
            raise PacketUnavailable("Invalid handoff schema.")
        binding = Binding(**payload["binding"])
        packet = _validate_context(payload["context"])
        raw_selection = payload["selected"]
        if (not isinstance(raw_selection,dict) or set(raw_selection) != {"required","optional","controls"}
                or any(not isinstance(values,list) for values in raw_selection.values())):
            raise PacketUnavailable("Invalid selected metadata.")
        selected = Selection(**{name:tuple(values) for name,values in raw_selection.items()})
        if (list(selected.required) != sorted(row["id"] for row in packet["records"] if row["required"])
                or list(selected.optional) != sorted(row["id"] for row in packet["records"] if not row["required"])
                or list(selected.controls) != sorted(selected.controls)
                or any(row["id"] in selected.controls and row["kind"] not in {"case","qualifier"} for row in packet["records"])
                or not _match(_digest(_preview(packet,binding.audience,selected.controls)),payload["preview_digest"])):
            raise PacketUnavailable("Preview and selected context disagree.")
        return envelope
    except (ValueError,UnicodeError,TypeError,KeyError,RecursionError):
        raise PacketUnavailable("Invalid handoff bytes.") from None


def preview(blob):
    """Return exactly the text bytes that were inspected; transfer stays off."""
    payload = inspect(blob)["payload"]
    return _preview(payload["context"]["packet"],payload["binding"]["audience"],payload["selected"]["controls"])


def match_local_reply(reply, inspected_blob, *, current_blob, now):
    """Correlation diagnostic only. Never consumes a reply or enables intake."""
    expected, active = inspect(inspected_blob), inspect(current_blob)
    now = instant(now)
    payload = expected["payload"]
    binding = payload["binding"]
    scope = payload["context"]["packet"]["scope"]
    same_audience_context = expected["digest"] == active["digest"]
    fields = {"handoff_digest":expected["digest"],"preview_digest":payload["preview_digest"],
              "product":scope["product"],"cohort":scope["cohort"],"product_revision":scope["revision"],
              "decision":binding["decision"],"decision_revision":binding["decision_revision"],
              "audience":binding["audience"],"authority_epoch":binding["authority_epoch"],"recipient_view":binding["recipient_view"]}
    ready = (same_audience_context and binding["created_at"] <= now < binding["expires_at"]
             and isinstance(reply,dict) and reply == fields)
    return {"state":"local_match" if ready else "stale_or_unavailable","transfer_allowed":False,"reply_consumed":False}
