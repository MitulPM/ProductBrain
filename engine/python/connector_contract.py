"""PRB-066: owner-scoped, bounded connector reads. No provider, socket, or writer.

The service supplies trusted, already authorized fake adapter code and grant
lookup; untrusted response identity/metadata never establishes authority.
"""
from dataclasses import dataclass, field
from math import isfinite
import re
from typing import Callable, Protocol

MAX_PAGE = 32
MAX_IDENT = 160
MAX_READS = 16
MAX_DISCOVERY = 4
MAX_RETRIES = 2
MAX_COOLDOWN = 120
MAX_FIELD_BYTES = 2048
MAX_NORMALIZED_BYTES = 32 * 1024
MAX_CURSOR_BYTES = 256
SAFE_FIELD = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
PRIVATE_FIELD = re.compile(r"(token|secret|credential|password|authorization|cookie|email|api_key|raw_user)", re.I)
Scalar = str | int | float | bool | None


@dataclass(frozen=True, repr=False)
class ProviderIdentity:
    provider: str
    account: str
    resource: str


@dataclass(frozen=True, repr=False)
class Binding:
    connector: str                 # Local configuration ID, never a provider ID.
    workspace: str
    product: str
    identity: ProviderIdentity


@dataclass(frozen=True, repr=False)
class Grant:
    binding: Binding
    id: str
    generation: int
    fields: frozenset[str]
    expires_at: int


@dataclass(frozen=True)
class Discovery:
    identity: ProviderIdentity
    title: str = field(repr=False)
    fields: tuple[str, ...] = ()


@dataclass(frozen=True, repr=False)
class ProviderRecord:
    source_id: str
    revision: str
    observed_at: int | None
    fields: tuple[tuple[str, Scalar], ...]
    deleted: bool = False
    identity: ProviderIdentity | None = None


@dataclass(frozen=True, repr=False)
class ProviderPage:
    identity: ProviderIdentity
    records: tuple[ProviderRecord, ...]
    next_cursor: str | None
    complete: bool


@dataclass(frozen=True, repr=False)
class Observation:
    binding: Binding
    grant_id: str
    grant_generation: int
    provider_source: str
    provider_revision: str
    observed_at: int | None
    recorded_at: int
    state: str
    coverage: str
    fields: tuple[tuple[str, Scalar], ...]

    @property
    def event_key(self):
        b = self.binding
        i = b.identity
        # Grant is provenance, not source identity. Equal provider IDs from
        # two providers, accounts, resources, or products are distinct.
        return (b.workspace, b.product, i.provider, i.account, i.resource,
                self.provider_source, self.provider_revision, self.state)


@dataclass(frozen=True, repr=False)
class Cursor:
    binding: Binding
    grant_id: str
    generation: int
    opaque: str = field(repr=False)


@dataclass(frozen=True, repr=False)
class PendingPage:
    events: tuple[Observation, ...]
    next_cursor: Cursor | None
    complete: bool
    checked_at: int


@dataclass(frozen=True)
class ReadResult:
    state: str
    page: PendingPage | None = field(default=None, repr=False)
    retry_at: int | None = None


@dataclass(frozen=True)
class Health:
    state: str
    last_good_at: int | None
    retry_at: int | None = None


class Retryable(Exception):
    """A transient provider failure. The service never logs exception details."""


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__()
        self.retry_after = retry_after


class Adapter(Protocol):
    """An already approved native/fake adapter, not a dynamic plugin loader."""
    def probe(self) -> ProviderIdentity: ...
    def discover(self, identity: ProviderIdentity) -> tuple[Discovery, ...]: ...
    def fetch_page(self, identity: ProviderIdentity, cursor: str | None, limit: int) -> ProviderPage: ...


class Rejected(ValueError):
    """All malformed or unapproved provider observations fail without metadata."""


def _bounded_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        return False
    try:
        # Reject embedded NUL. Ordinary instructions/markup stay inert text.
        return "\0" not in value and len(value.encode("utf-8")) <= limit
    except UnicodeEncodeError:
        return False


def _valid_field(value):
    return isinstance(value, str) and bool(SAFE_FIELD.fullmatch(value)) and not PRIVATE_FIELD.search(value)


def _identity(identity):
    return isinstance(identity, ProviderIdentity) and all(
        _bounded_text(value, MAX_IDENT) for value in (identity.provider, identity.account, identity.resource))


def _binding(binding):
    return isinstance(binding, Binding) and _identity(binding.identity) and all(
        _bounded_text(value, MAX_IDENT) for value in (binding.connector, binding.workspace, binding.product))


def _grant(grant, binding, now):
    return (isinstance(grant, Grant) and grant.binding == binding and _bounded_text(grant.id, MAX_IDENT)
            and type(grant.generation) is int and grant.generation >= 0
            and type(grant.expires_at) is int and type(now) is int and 0 <= now < grant.expires_at
            and isinstance(grant.fields, frozenset) and 1 <= len(grant.fields) <= 16
            and all(_valid_field(name) for name in grant.fields))


def _scalar_size(value):
    if value is None or type(value) is bool:
        return 8
    if type(value) is int and value.bit_length() <= 63:
        return 32
    if type(value) is float and isfinite(value):
        return 32
    if _bounded_text(value, MAX_FIELD_BYTES):
        return len(value.encode("utf-8"))
    raise Rejected()


def _exact(event):
    # Python treats True == 1 and 1 == 1.0, but provider types are provenance.
    return tuple((name,type(value).__name__,value) for name,value in event.fields),event.observed_at


def _cancelled(check):
    try:
        return check() is not False
    except Exception:
        return True


def normalize_page(binding: Binding, grant: Grant, page: ProviderPage, *, recorded_at: int) -> tuple[Observation, ...]:
    if not (_binding(binding) and _grant(grant,binding,recorded_at) and isinstance(page,ProviderPage) and
            page.identity == binding.identity and type(page.records) is tuple and len(page.records) <= MAX_PAGE and
            type(page.complete) is bool and (page.next_cursor is None if page.complete else
            _bounded_text(page.next_cursor,MAX_CURSOR_BYTES))):
        raise Rejected()
    result = {}
    bytes_used = 0
    for row in page.records:
        if not (isinstance(row,ProviderRecord) and (row.identity is None or row.identity == page.identity)
                and _bounded_text(row.source_id,MAX_IDENT) and _bounded_text(row.revision,MAX_IDENT)
                and (row.observed_at is None or type(row.observed_at) is int and 0 <= row.observed_at <= recorded_at)
                and type(row.deleted) is bool and type(row.fields) is tuple and len(row.fields) <= 64):
            raise Rejected()
        values = {}
        bytes_used += 2 * MAX_IDENT
        if not row.deleted:
            for entry in row.fields:
                if not isinstance(entry,tuple) or len(entry) != 2 or not isinstance(entry[0],str):
                    raise Rejected()
                name, value = entry
                if name not in grant.fields:
                    continue
                if name in values:
                    raise Rejected()
                bytes_used += len(name) + _scalar_size(value)
                values[name] = value
        if bytes_used > MAX_NORMALIZED_BYTES:
            raise Rejected()
        event = Observation(binding,grant.id,grant.generation,row.source_id,row.revision,row.observed_at,recorded_at,
                            "withdrawn" if row.deleted else "observed",
                            "complete" if page.complete else "partial",tuple(sorted(values.items())))
        other = result.get(event.event_key)
        if other is not None and _exact(other)!=_exact(event):
            raise Rejected()
        result[event.event_key] = event
    return tuple(result[key] for key in sorted(result))


class ConnectorSession:
    """Volatile scope + checkpoint protocol. No database or worker in this slice.

    Checkpoint only accepts the exact most recent pending object from this
    session after its trusted caller reports success. A persisted implementation
    must commit rows and cursor together in one transaction.
    """
    def __init__(self, adapter: Adapter, binding: Binding, read_grant: Callable[[], Grant | None],
                 now: Callable[[], int]):
        if not _binding(binding) or not callable(read_grant) or not callable(now):
            raise Rejected()
        self._adapter = adapter
        self._binding = binding
        self._read_grant = read_grant
        self._now = now
        self._scope = None
        self._cursor = None
        self._pending = None
        self._seen = {}
        self._last = None
        self._retry_at = None
        self._retries = 0
        self._reads = 0
        self._discoveries = 0
        self._complete = False
        self._busy = False
        self._state = "not_checked"

    @property
    def cursor(self):
        return self._cursor

    def health(self):
        if self._scope is not None:
            self._active(self._scope)
        return Health(self._state,self._last,self._retry_at)

    def _invalidate(self,state):
        self._state = state
        self._cursor = self._pending = self._retry_at = None
        self._seen.clear()
        return False

    def revoke(self):
        """Disable locally; never fetch or attempt remote revocation from this boundary."""
        self._invalidate("revoked")
        return self.health()

    def unregister(self):
        self._invalidate("unregistered")

    def _active(self,grant):
        if self._state in ("revoked","unregistered","scope_changed"):
            return False
        try:
            current = self._read_grant()
            if self._scope is not None and self._scope != current:
                return self._invalidate("scope_changed")
            valid = _grant(current,self._binding,self._now())
            if current != grant or not valid:
                if self._scope is not None and not valid:
                    return self._invalidate("scope_changed")
                return False
            self._scope = current
            return True
        except Exception:  # No provider or grant metadata in returned errors.
            return self._invalidate("scope_changed")

    def _probe(self):
        if self._adapter.probe() != self._binding.identity:
            return self._invalidate("scope_changed")
        return True

    def discover(self,grant):
        if not self._active(grant) or self._busy or self._discoveries>=MAX_DISCOVERY:
            return ()
        self._busy = True
        try:
            if not self._probe() or not self._active(grant):
                return ()
            self._discoveries += 1
            items = self._adapter.discover(self._binding.identity)
            if not self._active(grant) or not self._probe() or not self._active(grant):
                return ()
            if not isinstance(items,tuple) or len(items)>1:
                return ()
            if any(not isinstance(item,Discovery) or item.identity != self._binding.identity
                   or not _bounded_text(item.title,MAX_FIELD_BYTES) or not isinstance(item.fields,tuple)
                   or len(item.fields)>64 or any(not isinstance(field,str) for field in item.fields) for item in items):
                return ()
            return tuple(Discovery(item.identity,item.title,tuple(sorted(set(item.fields)&grant.fields))) for item in items)
        except Exception:
            return ()
        finally:
            self._busy = False

    def fetch_page(self,grant,cursor=None,limit=MAX_PAGE,*,cancelled=lambda:False):
        if (not self._active(grant) or self._busy or self._pending is not None or type(limit) is not int
                or not 1<=limit<=MAX_PAGE or cursor!=self._cursor):
            return ReadResult("unavailable")
        if self._complete:
            return ReadResult("complete")
        if self._reads>=MAX_READS or self._retries>MAX_RETRIES:
            self._state = "retry_exhausted"
            return ReadResult("retry_exhausted")
        if self._retry_at is not None and self._now()<self._retry_at:
            return ReadResult("cooldown",retry_at=self._retry_at)
        self._busy = True
        try:
            if _cancelled(cancelled):
                return ReadResult("cancelled")
            if not self._probe() or not self._active(grant):
                return ReadResult("unavailable")
            if _cancelled(cancelled):
                return ReadResult("cancelled")
            self._reads += 1
            raw = self._adapter.fetch_page(self._binding.identity,None if cursor is None else cursor.opaque,limit)
            if not self._active(grant) or not self._probe() or not self._active(grant):
                return ReadResult("unavailable")
            if _cancelled(cancelled):
                return ReadResult("cancelled")
            now = self._now()
            events = normalize_page(self._binding,grant,raw,recorded_at=now)
            previous = None if cursor is None else cursor.opaque
            if len(raw.records)>limit or (not raw.complete and raw.next_cursor==previous):
                raise Rejected()
            fresh = []
            for event in events:
                key = event.event_key
                exact = _exact(event)
                if key in self._seen:
                    if self._seen[key]!=exact: raise Rejected()
                else:
                    fresh.append(event)
            following = None if raw.complete else Cursor(self._binding,grant.id,grant.generation,raw.next_cursor)
            self._pending = PendingPage(tuple(fresh),following,raw.complete,now)
            self._retry_at = None
            self._retries = 0
            self._state = "pending"
            return ReadResult("pending",self._pending)
        except (RateLimited,Retryable) as failure:
            if not self._active(grant):
                return ReadResult("unavailable")
            if _cancelled(cancelled):
                return ReadResult("cancelled")
            self._retries += 1
            seconds = failure.retry_after if isinstance(failure,RateLimited) else 2 ** self._retries
            if type(seconds) is not int or not 1<=seconds<=MAX_COOLDOWN or self._retries>MAX_RETRIES:
                self._retries = MAX_RETRIES+1
                self._retry_at = None
                self._state = "retry_exhausted"
                return ReadResult("retry_exhausted")
            self._retry_at = self._now()+seconds
            self._state = "cooldown"
            return ReadResult("cooldown",retry_at=self._retry_at)
        except Exception:
            if self._state not in ("revoked","unregistered","scope_changed"):
                self._state = "unavailable"
            return ReadResult("unavailable")
        finally:
            self._busy = False

    def ready_to_commit(self,grant,page):
        if self._busy or not self._active(grant) or page is None or page is not self._pending:
            return False
        self._busy = True
        try:
            return self._probe() and self._active(grant)
        except Exception:
            return self._invalidate("scope_changed")
        finally:
            self._busy = False

    def checkpoint(self,grant,page,*,committed):
        if not self._active(grant) or page is None or page is not self._pending or type(committed) is not bool:
            return False
        if committed and not self.ready_to_commit(grant,page):
            return False
        self._pending = None
        if not committed:
            self._state = "retryable"
            return False
        for event in page.events:
            self._seen[event.event_key] = _exact(event)
        self._cursor = page.next_cursor
        self._last = page.checked_at
        self._complete = page.complete
        self._state = "current" if page.complete else "partial"
        return True
