"""Offline normalization of an exact read-only GitHub build evidence selection.

No HTTP client, credentials, runner, archive extraction, writes or approval.
Provider fixture fields are untrusted data, including hyperlinks and log text.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

if __package__:
    from .context_packet import ID
    from .evidence_store import _validate
    from .history_clock import instant
else:
    from context_packet import ID
    from evidence_store import _validate
    from history_clock import instant

SHA = re.compile(r"[0-9a-f]{40}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
OWNER = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\Z")
REPO = re.compile(r"[a-z0-9_.-]{1,100}\Z")
PERMISSIONS = frozenset({"contents:read","actions:read","checks:read"})
CONCLUSIONS = frozenset({"success","failure","neutral","cancelled","skipped","timed_out","action_required","startup_failure","stale"})
MAX_ARTIFACT = 32 * 1024
MAX_PROOF = 8 * 1024
MAX_ROWS = 128


class GitHubEvidenceUnavailable(ValueError):
    """Missing, invalid and unauthorized evidence are intentionally identical."""


def _ident(key):
    return isinstance(key,str) and bool(ID.fullmatch(key))


def _number(value):
    return type(value) is int and 1 <= value <= (1 << 63) - 1


def _raise():
    raise GitHubEvidenceUnavailable("The exact GitHub evidence is unavailable.")


@dataclass(frozen=True)
class Repository:
    account_id: int
    repository_id: int
    owner: str
    name: str

    def __post_init__(self):
        if (not _number(self.account_id) or not _number(self.repository_id)
                or not isinstance(self.owner,str) or not OWNER.fullmatch(self.owner)
                or not isinstance(self.name,str) or not REPO.fullmatch(self.name) or self.name in {".",".."}):
            _raise()

    def provider_identity(self):
        """ProviderIdentity constructor args for the connector session."""
        return {"provider":"github","account":str(self.account_id),"resource":str(self.repository_id)}

    def url(self, run, attempt):
        if not (_number(run) and _number(attempt)):
            _raise()
        return f"https://github.com/{self.owner}/{self.name}/actions/runs/{run}/attempts/{attempt}"


@dataclass(frozen=True)
class ReadPermit:
    workspace: str
    product: str
    grant_id: str
    generation: str
    repository: Repository
    permissions: frozenset[str]
    expires_at: str
    active: bool = True

    def __post_init__(self):
        if (not all(_ident(value) for value in (self.workspace,self.product,self.grant_id,self.generation))
                or not isinstance(self.repository,Repository) or self.permissions != PERMISSIONS
                or not isinstance(self.permissions,frozenset) or type(self.active) is not bool):
            _raise()
        try:
            instant(self.expires_at)
        except (ValueError,TypeError):
            _raise()


@dataclass(frozen=True)
class Selector:
    commit: str
    workflow: int
    run: int
    attempt: int
    check_id: int
    check_name: str
    artifact_id: int
    artifact_digest: str
    start_line: int
    end_line: int

    def __post_init__(self):
        if (not isinstance(self.commit,str) or not SHA.fullmatch(self.commit)
                or not isinstance(self.artifact_digest,str) or not HASH.fullmatch(self.artifact_digest)
                or not all(_number(value) for value in (self.workflow,self.run,self.attempt,self.check_id,self.artifact_id))
                or not isinstance(self.check_name,str) or not 1 <= len(self.check_name) <= 128
                or self.check_name != self.check_name.strip() or any(ord(ch) < 32 or ord(ch) > 126 for ch in self.check_name)
                or type(self.start_line) is not int or type(self.end_line) is not int
                or not 1 <= self.start_line <= self.end_line <= 4096 or self.end_line - self.start_line >= 32):
            _raise()


@dataclass(frozen=True)
class ReadRequest:
    workspace: str
    product: str
    grant_id: str
    generation: str
    repository: Repository
    target: Selector

    def __post_init__(self):
        if (not all(_ident(value) for value in (self.workspace,self.product,self.grant_id,self.generation))
                or not isinstance(self.repository,Repository) or not isinstance(self.target,Selector)):
            _raise()


@dataclass(frozen=True)
class RecordedFixture:
    """One disposable/mock snapshot. Rows contain untrusted normalized metadata."""
    runs: tuple
    checks: tuple
    artifacts: tuple

    def __post_init__(self):
        if any(not isinstance(rows,tuple) or len(rows)>MAX_ROWS for rows in (self.runs,self.checks,self.artifacts)):
            _raise()


def _exact(rows, filters, safe_fields):
    hits = [tuple(row.get(key) for key in safe_fields) for row in rows if isinstance(row,dict)
            and all(key in row and type(row[key]) is type(value) and row[key] == value for key,value in filters.items())]
    if not hits or any(candidate != hits[0] for candidate in hits[1:]):
        _raise()
    return dict(zip(safe_fields,hits[0],strict=True))


@dataclass(frozen=True)
class Proof:
    target: Selector
    source_id: str
    revision: str
    observed_at: str
    retrieved_at: str
    conclusion: str
    original_digest: str
    excerpt_digest: str
    excerpt: bytes
    canonical_run_url: str

    def provider_fields(self):
        """Candidate fields for a PRB-066 caller's audited allowlist/filter."""
        target = self.target
        return {"commit":target.commit,"workflow":target.workflow,"run":target.run,"attempt":target.attempt,
                "check_id":target.check_id,"check_name":target.check_name,"artifact_id":target.artifact_id,
                "conclusion":self.conclusion,"original_digest":self.original_digest,"excerpt_digest":self.excerpt_digest,
                "line_start":target.start_line,"line_end":target.end_line,"excerpt":self.excerpt.decode("utf-8","strict"),
                "content_type":"text/plain; charset=utf-8","canonical_run_url":self.canonical_run_url,
                "provenance":"recorded_provider_fixture","coverage":"exact_selected_excerpt",
                "behavior_proven":False}


def read_fixture(permit, requested, recorded, *, now, cursor=None):
    """Read only after checking the caller's current local authority snapshot."""
    # This is an exact, point-in-time proof read, not connector pagination.
    # An external or stale cursor cannot change the requested build.
    if cursor is not None or not isinstance(permit,ReadPermit) or not isinstance(requested,ReadRequest) or not isinstance(recorded,RecordedFixture):
        _raise()
    try:
        now = instant(now)
    except (ValueError,TypeError):
        _raise()
    if (not permit.active or now >= permit.expires_at
            or (permit.workspace,permit.product,permit.grant_id,permit.generation,permit.repository)
            != (requested.workspace,requested.product,requested.grant_id,requested.generation,requested.repository)):
        _raise()

    repo, wanted = permit.repository, requested.target
    identity = {"account_id":repo.account_id,"repository_id":repo.repository_id,
                "owner":repo.owner,"repo":repo.name,"head_sha":wanted.commit,
                "workflow_id":wanted.workflow,"run_id":wanted.run,"run_attempt":wanted.attempt}
    run = _exact(recorded.runs,{**identity,"head_repository_id":repo.repository_id},
                 ("status","completed_at","html_url"))
    run_url = repo.url(wanted.run,wanted.attempt)
    if run["status"] != "completed" or run["html_url"] not in (None, run_url):
        _raise()
    try:
        observed = instant(run["completed_at"])
    except (ValueError,TypeError):
        _raise()
    if observed > now:
        _raise()

    exact_check = {"check_id":wanted.check_id,"check_name":wanted.check_name}
    check = _exact(recorded.checks,{**identity,**exact_check},("status","conclusion","html_url"))
    if (check["status"] != "completed" or not isinstance(check["conclusion"],str)
            or check["conclusion"] not in CONCLUSIONS or check["html_url"] not in (None,run_url)):
        _raise()

    artifact = _exact(recorded.artifacts,{**identity,**exact_check,"artifact_id":wanted.artifact_id},
                      ("content_type","body","digest","expired","html_url"))
    raw = artifact["body"]
    expected_artifact_url = run_url + f"/artifacts/{wanted.artifact_id}"
    if (artifact["expired"] is not False or artifact["content_type"] != "text/plain; charset=utf-8"
            or not isinstance(raw,bytes) or not 1 <= len(raw) <= MAX_ARTIFACT or artifact["digest"] != wanted.artifact_digest
            or sha256(raw).hexdigest() != wanted.artifact_digest or artifact["html_url"] not in (None,expected_artifact_url)):
        _raise()
    try:
        spans = _validate(raw)
        excerpt = raw[spans[wanted.start_line-1][0]:spans[wanted.end_line-1][1]]
    except (ValueError,IndexError,UnicodeError):
        _raise()
    if not 1 <= len(excerpt)<=MAX_PROOF:
        _raise()

    origin = (f"github:{repo.account_id}:{repo.repository_id}:{wanted.workflow}:{wanted.run}:"
              f"{wanted.attempt}:{wanted.check_id}:{wanted.artifact_id}:{wanted.start_line}:{wanted.end_line}")
    source_id = "gh:" + sha256(origin.encode("ascii")).hexdigest()
    revision_record = f"{wanted.commit}:{wanted.artifact_digest}:{observed}:{check['conclusion']}"
    revision = sha256(revision_record.encode("ascii")).hexdigest()
    return Proof(wanted,source_id,revision,observed,now,check["conclusion"],wanted.artifact_digest,
                 sha256(excerpt).hexdigest(),excerpt,run_url)


def portable_fallback():
    """Preserve manual acquisition as a separate, permission-neutral route."""
    return {"state":"use_portable_evidence","provider_read":False,"attach_automatically":False}
