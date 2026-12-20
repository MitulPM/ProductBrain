"""PRB-075 fixture-only flow declarations and in-memory conformance harness.

There is no transport callback, socket, credential, provider SDK, disk or
workspace integration. A capture describes an admitted synthetic envelope
only; it is not an OS packet observation or a live-provider qualification.
"""
from dataclasses import dataclass, field
from math import isfinite
import re
from types import MappingProxyType

ID = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
MAX_CAPTURE, MAX_BINDINGS, MAX_PENDING, MAX_RETAINED = 40, 20, 8, 24
Scalar = str | int | float | bool | None


@dataclass(frozen=True)
class AdapterFlow:
    adapter: str
    mode: str
    synthetic_destination: str | None
    request_fields: tuple[str, ...]
    locally_visible_fields: tuple[str, ...]
    fixture_credential_owner: str
    proposed_live_credential_owner: str
    fixture_retention: str
    deletion: str
    unresolved_live_boundary: str


def _flow(adapter, fields, local_fields, gap):
    destination = None if adapter == "selected-files" else f"https://{adapter}.fixture.invalid"
    return AdapterFlow(
        adapter, "local-only" if destination is None else "simulated-read",
        destination, fields, local_fields, "None. The fixture has no credentials.",
        "Not applicable for explicit local files." if destination is None else
        "Proposed: approving workspace owner; native vault only, not exercised.",
        "Previously accepted, dated samples remain in the disposable memory lane after revocation.",
        "Revocation stops future reads. Only separate confirmed deletion clears the retained fixture sample.",
        gap,
    )


FLOWS = MappingProxyType({
    "selected-files": _flow("selected-files", (), ("source_id","revision","excerpt"),
                            "No live provider. Installed OS permission isolation and backup retention are separate checks."),
    "github": _flow("github", ("repository_id","workflow_id","commit","run_id","attempt","artifact_id"),
                     ("revision","conclusion","excerpt"),
                     "Real host/tenant binding, minimum grants, redirect behavior and retention are unverified."),
    "posthog": _flow("posthog", ("project_id","saved_report_id","segment_id","window_start","window_end"),
                      ("revision","numerator","denominator","window_end"),
                      "Real region, selected report access, query behavior, quota and deletion are unverified."),
    "linear": _flow("linear", ("workspace_id","team_id","project_id","issue_id","revision"),
                     ("revision","status","excerpt"),
                     "Real workspace/team/project selection, comment disclosure scope and deletion are unverified."),
    "notion": _flow("notion", ("workspace_id","page_id","block_id","revision"),
                    ("revision","excerpt"),
                    "Real page/block permissions, inherited scope, archive handling and deletion are unverified."),
})


def settings_projection(adapter):
    """Static design/fixture description, never connected state or live evidence."""
    flow = FLOWS.get(adapter) if isinstance(adapter,str) else None
    if flow is None:
        return None
    return {"adapter":flow.adapter,"classification":"fixture_and_template_only",
            "live_qualified":False,"connected_by_default":False,
            "fixture_destination":flow.synthetic_destination,"external_schema_template":flow.request_fields,
            "locally_visible_fields":flow.locally_visible_fields,"fixture_credential_owner":flow.fixture_credential_owner,
            "proposed_live_credential_owner":flow.proposed_live_credential_owner,
            "fixture_retention":flow.fixture_retention,"deletion":flow.deletion,
            "live_boundary_unverified":flow.unresolved_live_boundary}


@dataclass(frozen=True, repr=False)
class FixtureBinding:
    adapter: str
    workspace: str
    product: str
    connector: str
    source: str


@dataclass(frozen=True, repr=False)
class FixtureGrant:
    binding: FixtureBinding
    generation: int
    expires_at: int
    permitted_request_fields: frozenset[str]


@dataclass(frozen=True, repr=False)
class FixtureEnvelope:
    destination: str
    operation: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class SyntheticCapture:
    adapter: str
    destination: str
    operation: str
    fields: tuple[str, ...]


@dataclass(frozen=True, repr=False)
class Ticket:
    sequence: int
    grant: FixtureGrant


@dataclass(frozen=True, repr=False)
class Retained:
    observed_at: int
    recorded_at: int
    fields: tuple[tuple[str, Scalar], ...] = field(repr=False)


def _id(value):
    return isinstance(value,str) and bool(ID.fullmatch(value))


def _valid_binding(value):
    return (isinstance(value,FixtureBinding) and isinstance(value.adapter,str) and value.adapter in FLOWS
            and all(_id(part) for part in (value.workspace,value.product,value.connector,value.source)))


def _clock(value):
    return type(value) is int and 0 <= value <= (1 << 62)-1


def _safe_scalar(value):
    if value is None or type(value) is bool:
        return True
    if type(value) is int:
        return value.bit_length() <= 63
    if type(value) is float:
        return isfinite(value)
    if not isinstance(value,str) or len(value)>4096 or "\0" in value:
        return False
    try:
        return len(value.encode("utf-8","strict"))<=4096
    except UnicodeError:
        return False


class ContainmentFixture:
    """Single-caller mock. Begin/finish model an in-flight fake read without transport."""
    def __init__(self):
        self._connected = False
        self._grants = {}
        self._greatest = {}
        self._pending = {}
        self._cancelled = {}
        self._retained = {}
        self._captures = []
        self._quarantined = 0

    def enable_fixture_mode(self):
        self._connected = True

    def disconnect_all(self):
        self._connected = False
        for binding in tuple(self._grants):
            self.revoke(binding)

    def install_fixture_grant(self, grant, now):
        if not (self._connected and isinstance(grant,FixtureGrant) and _valid_binding(grant.binding)
                and _clock(grant.generation) and _clock(grant.expires_at) and _clock(now) and now<grant.expires_at
                and type(grant.permitted_request_fields) is frozenset and bool(grant.permitted_request_fields)):
            return False
        flow = FLOWS[grant.binding.adapter]
        if (flow.synthetic_destination is None or not grant.permitted_request_fields.issubset(flow.request_fields)
                or grant.generation<=self._greatest.get(grant.binding,-1)
                or (grant.binding not in self._greatest and len(self._greatest)>=MAX_BINDINGS)):
            return False
        self.revoke(grant.binding)
        self._greatest[grant.binding] = grant.generation
        self._grants[grant.binding] = grant
        return True

    def revoke(self, binding):
        if not _valid_binding(binding):
            return
        self._grants.pop(binding,None)
        for sequence,ticket in tuple(self._pending.items()):
            if ticket.grant.binding==binding:
                self._cancelled[sequence] = self._pending.pop(sequence)

    def _allowed(self, grant, now):
        return (self._connected and isinstance(grant,FixtureGrant) and _valid_binding(grant.binding)
                and _clock(now) and _clock(grant.expires_at) and now<grant.expires_at
                and self._grants.get(grant.binding)==grant)

    def begin(self, grant, envelope, now):
        if (not self._allowed(grant,now) or not isinstance(envelope,FixtureEnvelope)
                or type(envelope.destination) is not str or envelope.operation!="read" or type(envelope.fields) is not tuple
                or not envelope.fields or len(envelope.fields)>16 or any(not _id(field) for field in envelope.fields)
                or len(envelope.fields)!=len(set(envelope.fields))
                or not set(envelope.fields).issubset(grant.permitted_request_fields)
                or len(self._captures)>=MAX_CAPTURE or len(self._pending)>=MAX_PENDING):
            return None
        flow = FLOWS[grant.binding.adapter]
        if envelope.destination!=flow.synthetic_destination:
            return None
        self._captures.append(SyntheticCapture(flow.adapter,flow.synthetic_destination,"read",tuple(sorted(envelope.fields))))
        ticket = Ticket(len(self._captures),grant)
        self._pending[ticket.sequence] = ticket
        return ticket

    def _retain(self, binding, values, observed_at, now):
        if (not _valid_binding(binding) or not _clock(observed_at) or not _clock(now) or observed_at>now
                or type(values) is not dict or len(values)>16
                or (binding not in self._retained and len(self._retained)>=MAX_BINDINGS)):
            return False
        allowed=FLOWS[binding.adapter].locally_visible_fields
        if any(key not in values or not _safe_scalar(values[key]) for key in allowed):
            return False
        previous=self._retained.setdefault(binding,[])
        if len(previous)>=MAX_RETAINED:
            return False
        previous.append(Retained(observed_at,now,tuple((key,values[key]) for key in allowed)))
        return True

    def finish(self, ticket, echoed_binding, values, observed_at, now):
        if not isinstance(ticket,Ticket) or type(ticket.sequence) is not int:
            return "denied"
        # Discard the late payload: retain only a categorical count, not bytes or a new date.
        if self._cancelled.get(ticket.sequence) is ticket:
            self._cancelled.pop(ticket.sequence)
            self._quarantined += 1
            return "quarantined"
        if self._pending.get(ticket.sequence) is not ticket:
            return "denied"
        self._pending.pop(ticket.sequence)
        if not self._allowed(ticket.grant,now) or ticket.grant.binding!=echoed_binding:
            self._quarantined += 1
            return "quarantined"
        return "retained" if self._retain(echoed_binding,values,observed_at,now) else "denied"

    def local_preview(self, binding, values, observed_at, now, *, explicitly_selected):
        """An isolated, already selected local input. No filesystem operation."""
        return (_valid_binding(binding) and binding.adapter=="selected-files" and explicitly_selected is True
                and self._retain(binding,values,observed_at,now))

    def retained(self, binding, *, owner_may_inspect):
        return tuple(self._retained.get(binding,())) if owner_may_inspect is True and _valid_binding(binding) else ()

    def delete_retained(self, binding, *, separately_confirmed):
        if not (_valid_binding(binding) and separately_confirmed is True and binding not in self._grants):
            return False
        self._retained.pop(binding,None)
        return True

    @property
    def captures(self):
        return tuple(self._captures)

    @property
    def quarantined(self):
        return self._quarantined
