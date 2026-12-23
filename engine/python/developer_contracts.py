"""Deterministic, local-only engineering and QA serializers.

Receives typed assertions from a trusted owner scope. Never parses prose into
assertions, grants permissions, submits a reply or sends an artifact.
"""
from dataclasses import dataclass
import csv
from hashlib import sha256
from io import StringIO
import json
import re
import unicodedata

if __package__:
    from .context_packet import ID, SOURCE, Scope
    from .portable_handoff import inspect, PacketUnavailable
    from .history_clock import instant
else:
    from context_packet import ID, SOURCE, Scope
    from portable_handoff import inspect, PacketUnavailable
    from history_clock import instant

SCHEMA = "productbrain-developer-contract-v1"
FORMATS = {"engineering-markdown":"engineering","coding-agent-json":"coding-agent","qa-csv":"qa"}
LIMIT = 128 * 1024
MAX_CHECKS = 64
MAX_FIELDS = 24
MAX_TEXT = 8192


class ContractUnavailable(ValueError):
    """Missing or non-authorized typed assertions."""


class SerializerUnavailable(ValueError):
    """An individual serializer is disabled or lacks evidence of compatibility."""


def _text(value):
    if not isinstance(value,str) or not 1 <= len(value) <= MAX_TEXT or not value.strip() or "\0" in value:
        return False
    try:
        value.encode("utf-8")
        return True
    except UnicodeError:
        return False


def _valid_scope(scope):
    return (isinstance(scope,Scope) and all(isinstance(value,str) and ID.fullmatch(value)
            for value in (scope.product,scope.cohort,scope.revision)) and isinstance(scope.excluded,tuple)
            and len(scope.excluded)<=MAX_CHECKS and all(isinstance(value,str) and ID.fullmatch(value)
            for value in scope.excluded) and len(set(scope.excluded))==len(scope.excluded)
            and scope.cohort not in scope.excluded)


def _texts(items):
    return isinstance(items,tuple) and len(items) <= MAX_FIELDS and all(_text(item) for item in items)


@dataclass(frozen=True)
class Check:
    scope: Scope
    id: str
    wording: str
    ready: bool
    expected: tuple[str,...]
    forbidden: tuple[str,...]
    refs: tuple[str,...]
    risks: tuple[str,...] = ()
    blocked_reason: str | None = None

    def __post_init__(self):
        if (not _valid_scope(self.scope) or not isinstance(self.id,str) or not ID.fullmatch(self.id)
                or not _text(self.wording) or type(self.ready) is not bool
                or not all(_texts(values) for values in (self.expected,self.forbidden,self.risks))
                or not isinstance(self.refs,tuple) or len(self.refs)>MAX_FIELDS
                or any(not isinstance(ref,str) or not SOURCE.fullmatch(ref) for ref in self.refs)
                or len(set(self.refs)) != len(self.refs)):
            raise ContractUnavailable("Use explicit scoped typed checks.")
        if self.ready:
            if not self.expected or not self.refs or self.blocked_reason is not None:
                raise ContractUnavailable("A ready check requires an expected result and an exact source.")
        elif self.expected or not _text(self.blocked_reason):
            raise ContractUnavailable("A blocked check cannot assert a positive outcome.")


def _wire(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")


def _digest(value):
    return sha256(_wire(value)).hexdigest()


def sheet_cell(value):
    """Prefix formula-like text without changing the underlying authored value.

    The normalization/leading-stripping probe is used only for detection.
    CSV quoting alone does not make a spreadsheet formula safe.
    """
    normalized = unicodedata.normalize("NFKC", value)
    offset = 0
    while offset < len(normalized) and (normalized[offset].isspace()
            or unicodedata.category(normalized[offset]) in {"Cc","Cf"}):
        offset += 1
    dangerous = normalized[offset:offset+1] in ("=", "+", "-", "@")
    return ("'" + value, True) if dangerous else (value, False)


def _scope_dict(scope):
    return {"product":scope.product,"cohort":scope.cohort,"revision":scope.revision,
            "excluded":sorted(scope.excluded)}


def build(portable_wire, checks, allowed_sources, *, format_id, now, disabled=frozenset()):
    """Build one output only from a matching, inspected portable v2 envelope."""
    if (not isinstance(disabled,frozenset) or not disabled <= set(FORMATS) | {"gherkin"}
            or not isinstance(format_id,str) or format_id not in FORMATS or format_id in disabled):
        # Gherkin stays unavailable even when not explicitly disabled.
        raise SerializerUnavailable("This serializer is not available.")
    if (not isinstance(checks,tuple) or not 1 <= len(checks) <= MAX_CHECKS
            or not isinstance(allowed_sources,frozenset) or len(allowed_sources)>512):
        raise ContractUnavailable("A bounded authorized set of checks is required.")
    try:
        envelope = inspect(portable_wire)
    except PacketUnavailable:
        raise ContractUnavailable("The exact local handoff is unavailable.") from None
    payload = envelope["payload"]
    binding = payload["binding"]
    if binding["audience"] != FORMATS[format_id]:
        raise ContractUnavailable("Create a fresh handoff for this format and audience.")
    try:
        moment = instant(now)
    except (ValueError,TypeError):
        raise ContractUnavailable("An authoritative UTC clock is required.") from None
    if not binding["created_at"] <= moment < binding["expires_at"]:
        raise ContractUnavailable("Create a fresh handoff before rendering a new contract.")

    packet = payload["context"]["packet"]
    scope = packet["scope"]
    protected = frozenset(payload["selected"]["controls"])
    selected = {row["id"]:row for row in packet["records"]}
    used, lines = set(), []
    for check in checks:
        if (not isinstance(check,Check) or _scope_dict(check.scope) != scope
                or check.id in used or check.id not in selected):
            raise ContractUnavailable("A selected check is unavailable.")
        record = selected[check.id]
        if (check.wording != record["wording"]
                or any((check.id,ref) not in allowed_sources or ref not in record["sources"] for ref in check.refs)
                or (record["kind"] in {"open-question","rejected-alternative"} and check.ready)
                or (check.id in protected and (not check.forbidden or set(check.refs) != set(record["sources"])))):
            raise ContractUnavailable("Exact wording, citation scope or protected coverage is unavailable.")
        used.add(check.id)
        lines.append({
            "id":check.id,"kind":record["kind"],"wording":check.wording,"status":"ready" if check.ready else "blocked",
            "expected":list(check.expected),"forbidden":list(check.forbidden),"refs":sorted(check.refs),
            "risks":list(check.risks),"blockedReason":check.blocked_reason,"protected":check.id in protected,
        })
    # Any selected case/qualifier must be deliberately typed or separately
    # recorded as blocked. Only reviewed rejection/history may be omitted.
    mandatory = protected | {row["id"] for row in packet["records"]
                              if row["required"] or row["kind"] in {"case","qualifier","open-question"}}
    if not mandatory <= used:
        raise ContractUnavailable("A selected case or protection has no check or explicit block.")

    lines.sort(key=lambda row:row["id"])
    body = {"schema":SCHEMA,"handoffDigest":envelope["digest"],"handoffPreviewDigest":payload["preview_digest"],
            "checksDigest":_digest(lines),"scope":scope,"decision":binding["decision"],"decisionRevision":binding["decision_revision"],
            "audience":binding["audience"],"templateRevision":binding["template_revision"],
            "createdAt":binding["created_at"],"expiresAt":binding["expires_at"],
            "checks":lines,"transferAllowed":False,"executionAllowed":False}
    artifact = {**body,"digest":_digest(body)}
    renderer = {"engineering-markdown":_markdown,"coding-agent-json":_wire,"qa-csv":_csv}[format_id]
    rendered = renderer(artifact)
    if len(rendered)>LIMIT:
        raise ContractUnavailable("The exact contract will not fit the output limit.")
    return rendered


def _markdown(artifact):
    body = _wire(artifact).decode("utf-8")
    # Source lines are JSON-escaped and kept inside one inert fenced block.
    # A longer fence covers even source text containing a run of fence marks.
    longest = max((len(run) for run in re.findall(r"`+",body)),default=0)
    fence = "`" * max(3,longest+1)
    return ("# Engineering checks\n\n"
            "Local preview. These checks are not executed or sent by ProductBrain.\n\n"
            f"{fence}json\n{body}\n{fence}\n").encode("utf-8")


def _csv(artifact):
    meta_columns = ["scope","decision","decisionRevision","audience","templateRevision",
                    "createdAt","expiresAt","handoffDigest","handoffPreviewDigest","checksDigest",
                    "schema","digest","transferAllowed","executionAllowed"]
    check_columns = ["id","kind","wording","status","expected","forbidden","refs","risks","blockedReason","protected"]
    return _csv_columns(artifact, meta_columns, check_columns)


def _csv_columns(artifact, meta_columns, check_columns):
    """Shared deterministic spreadsheet formula protection for authorized schemas."""
    shared = {key:value for key,value in artifact.items() if key != "checks"}
    target = StringIO(newline="")
    writer = csv.DictWriter(target,fieldnames=meta_columns+check_columns+["neutralizedColumns"],quoting=csv.QUOTE_ALL,lineterminator="\r\n")
    writer.writeheader()
    for row in artifact["checks"]:
        source = {**shared,**row}
        cooked, neutralized = {}, []
        for key in meta_columns+check_columns:
            value = source[key]
            if isinstance(value,str):
                cooked[key], danger = sheet_cell(value)
                if danger:
                    neutralized.append(key)
            else:
                cooked[key] = _wire(value).decode("utf-8")
        cooked["neutralizedColumns"] = _wire(neutralized).decode("utf-8")
        writer.writerow(cooked)
    return target.getvalue().encode("utf-8")
