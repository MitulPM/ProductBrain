"""Exact selected Linear issue intent from a recorded fixture, never policy or deployment.

The caller needs a trusted grant lookup and an independently selected case binding.
Provider prose, links and actor metadata cannot issue grants, update cases, or execute.
"""
from dataclasses import dataclass, field
import json
import re

if __package__:
    from .history_clock import instant
else:
    from history_clock import instant

ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
STATUS = frozenset(("triage","backlog","planned","in_progress","done","closed","canceled"))
FIELDS = frozenset(("title","description","status","editor_id","selected_link"))
MAX_SNAPSHOTS = 32
MAX_TEXT = 8192
MAX_BYTES = 48 * 1024
UNAVAILABLE = {"state":"unavailable"}


def _id(value):
    return isinstance(value,str) and bool(ID.fullmatch(value))


def _text(value,max_bytes):
    if not isinstance(value,str) or not value.strip() or len(value)>max_bytes or "\x00" in value:
        return False
    try:
        return len(value.encode("utf-8","strict"))<=max_bytes
    except UnicodeError:
        return False


@dataclass(frozen=True, repr=False)
class LinearScope:
    workspace: str              # Local owner scope.
    product: str
    account: str                # Stable Linear workspace, not a display name.
    team: str
    project: str

    def provider_identity(self):
        return {"provider":"linear","account":self.account,"resource":f"{self.team}/{self.project}"}

    def matches(self,row):
        return (row.get("account"),row.get("team"),row.get("project"))==(self.account,self.team,self.project)


@dataclass(frozen=True, repr=False)
class IntentGrant:
    scope: LinearScope
    id: str
    generation: int
    selected_issues: frozenset[str]
    fields: frozenset[str]
    expires_at: str
    active: bool = True


@dataclass(frozen=True, repr=False)
class CaseBacklink:
    """Trusted local mapping; provider-authored prose cannot create one."""
    scope: LinearScope
    issue: str
    local_case: str
    case_revision: str
    provider_link_id: str


@dataclass(frozen=True, repr=False)
class IntentRequest:
    scope: LinearScope
    grant_id: str
    generation: int
    issue: str
    local_case: str
    case_revision: str
    exact_revision: str | None = None


@dataclass(frozen=True, repr=False)
class RecordedIssue:
    # Recorded time belongs to the local reader, not the provider payload.
    retrieved_at: str
    payload: dict = field(repr=False)


@dataclass(frozen=True, repr=False)
class Observation:
    scope: LinearScope
    issue: str
    revision: str
    changed_at: str
    retrieved_at: str
    editor_id: str
    title: str
    description: str
    status: str
    link_state: str
    grant_id: str
    grant_generation: int

    def identity(self):
        scope=self.scope
        return ("linear",scope.account,scope.team,scope.project,self.issue,self.revision)

    def _exact_content(self):
        return (self.title,self.description,self.status,self.changed_at,self.editor_id,self.link_state)

    def wire(self):
        return {"source":{"provider":"linear","account":self.scope.account,"team":self.scope.team,
                          "project":self.scope.project,"issue":self.issue,"revision":self.revision},
                "edited_at":self.changed_at,"recorded_at":self.retrieved_at,"editor_id":self.editor_id,
                "title":self.title,"text":self.description,"status":self.status,"link_state":self.link_state,
                "content_type":"text/plain; charset=utf-8","authority":"reported_intent",
                "deployment_proven":False,"knowledge_approved":False}


def _scope(scope):
    return (isinstance(scope,LinearScope) and all(_id(value) for value in
            (scope.workspace,scope.product,scope.account,scope.team,scope.project)))


def _permit(grant,request,link,now):
    return (isinstance(grant,IntentGrant) and _scope(request.scope) and type(grant.active) is bool and grant.active
            and isinstance(grant.selected_issues,frozenset) and 1<=len(grant.selected_issues)<=16
            and all(_id(value) for value in grant.selected_issues)
            and type(grant.fields) is frozenset and grant.fields==FIELDS
            and all(_id(value) for value in (grant.id,request.grant_id,request.issue,request.local_case,
                                             request.case_revision,link.provider_link_id))
            and (request.exact_revision is None or _id(request.exact_revision))
            and type(grant.generation) is int and type(request.generation) is int and grant.generation>=0
            and (grant.scope,grant.id,grant.generation)==(request.scope,request.grant_id,request.generation)
            and (link.scope,link.issue,link.local_case,link.case_revision)==
                (request.scope,request.issue,request.local_case,request.case_revision)
            and request.issue in grant.selected_issues and now<instant(grant.expires_at))


def selected_intent(read_grant, request, link, recorded, *, now, known_at=None):
    """Return only selected reported intent, or one undifferentiated refusal.

    Authority lookup is provided by the trusted host. This method performs
    no IPC, network I/O, writes, policy promotion or source lookup by name.
    """
    try:
        now=instant(now)
        cutoff=now if known_at is None else instant(known_at)
        if (not callable(read_grant) or not isinstance(request,IntentRequest)
                or not isinstance(link,CaseBacklink) or type(recorded) is not tuple
                or len(recorded)>MAX_SNAPSHOTS or cutoff>now):
            return dict(UNAVAILABLE)
        grant=read_grant()
        if not _permit(grant,request,link,now):
            return dict(UNAVAILABLE)
        found={}
        byte_budget=0
        for candidate in recorded:
            if not isinstance(candidate,RecordedIssue) or type(candidate.payload) is not dict:
                continue
            row=candidate.payload
            if not request.scope.matches(row) or row.get("issue")!=request.issue:
                continue  # Never inspect or report names/metadata outside the selected source.
            received=instant(candidate.retrieved_at)
            if received>cutoff or (request.exact_revision is not None and row.get("revision")!=request.exact_revision):
                continue  # Not yet known at this cutoff, or not the exact asked-for revision.
            changed=instant(row.get("edited_at"))
            revision=row.get("revision")
            editorial_id=row.get("editor_id")
            title,body,status=row.get("title"),row.get("description"),row.get("status")
            if (changed>received or not _id(revision) or not _id(editorial_id) or not _text(title,512)
                    or not _text(body,MAX_TEXT) or not isinstance(status,str) or status not in STATUS):
                return dict(UNAVAILABLE)
            byte_budget+=len(title.encode("utf-8"))+len(body.encode("utf-8"))
            if byte_budget>MAX_BYTES:
                return dict(UNAVAILABLE)
            raw_link=row.get("selected_link")
            state="unknown"
            if type(raw_link) is dict and raw_link.get("id")==link.provider_link_id:
                state={"present":"linked","deleted":"withdrawn"}.get(raw_link.get("state"),"unknown")
            candidate=Observation(request.scope,request.issue,revision,changed,received,editorial_id,title,body,status,
                                  state,grant.id,grant.generation)
            previous=found.get(revision)
            if previous is not None and previous._exact_content()!=candidate._exact_content():
                return dict(UNAVAILABLE)  # Ambiguous bytes for an immutable revision: never choose by order.
            if previous is None or previous.retrieved_at>received:
                found[revision]=candidate
        current=read_grant()
        if not found or current!=grant or not _permit(current,request,link,now):
            return dict(UNAVAILABLE)  # Revoke or rotate while projecting.
        rows=sorted(found.values(),key=lambda row:(row.changed_at,row.revision))
        latest=[row for row in rows if row.changed_at==rows[-1].changed_at]
        exact=request.exact_revision is not None
        return {"state":"linear_intent","mode":"exact_revision" if exact else "history",
                "case":{"id":link.local_case,"revision":link.case_revision},
                "current_revision":latest[0].revision if not exact and len(latest)==1 else None,
                "backlink":"unknown" if exact else latest[0].link_state if len(latest)==1 else "ambiguous",
                "observations":[row.wire() for row in rows],"authority":"read_only_report",
                "outbound_update":False,"knowledge_approved":False}
    except Exception:  # Never forward a provider or grant lookup diagnostic.
        return dict(UNAVAILABLE)


def preview_manual_file(raw):
    """Separate owner-selected local JSON excerpt; never restore a connector or link."""
    if not isinstance(raw,bytes) or not 0<len(raw)<=10_240:
        return dict(UNAVAILABLE)
    def unique(pairs):
        mapping=dict(pairs)
        if len(pairs)!=len(mapping):
            raise ValueError("Duplicate metadata.")
        return mapping
    try:
        source=json.loads(raw.decode("utf-8","strict"),object_pairs_hook=unique)
        if (type(source) is not dict or set(source)!={"title","excerpt"} or
                not _text(source["title"],512) or not _text(source["excerpt"],MAX_TEXT)):
            return dict(UNAVAILABLE)
        return {"state":"manual_preview","title":source["title"],"text":source["excerpt"],
                "content_type":"text/plain; charset=utf-8","authority":"unbound_local_preview",
                "knowledge_approved":False,"outbound_update":False}
    except (ValueError,TypeError,UnicodeError,RecursionError):
        return dict(UNAVAILABLE)
