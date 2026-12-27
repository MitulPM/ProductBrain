"""Server-side, purpose-limited local evidence grants. Never log bearer tokens."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re
from secrets import token_hex
import time

_FIELDS = frozenset({"reference", "caption", "encoding", "content_sha", "bytes", "lines"})
_OPAQUE_ID = re.compile(r"[a-zA-Z0-9_-]{1,96}\Z")
_TOKEN = re.compile(r"[a-f0-9]{64}\Z")
_REF = re.compile(r"[a-zA-Z0-9:_-]{1,128}#text\Z")
_DB = """CREATE TABLE IF NOT EXISTS local_grants (
  grant_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, incarnation TEXT NOT NULL,
  principal TEXT NOT NULL, product TEXT NOT NULL, operation TEXT NOT NULL,
  allowed_ref TEXT NOT NULL, fields TEXT NOT NULL,
  expires INTEGER NOT NULL, generation INTEGER NOT NULL, revoked INTEGER NOT NULL
)"""


class Denied(ValueError):
    """Use one public rejection for all unavailable grant decisions."""

    def __init__(self):
        super().__init__("Access is not available.")


@dataclass(frozen=True)
class ReadLease:
    token_hash: str = field(repr=False)
    grant_id: str
    generation: int
    incarnation: str
    principal: str
    product: str
    operation: str
    reference: str
    fields: tuple
    expires: int


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _fields(fields):
    if not isinstance(fields, (tuple, list)) or not fields:
        raise Denied()
    if not all(isinstance(f, str) and f in _FIELDS for f in fields):
        raise Denied()
    if len(fields) != len(set(fields)):
        raise Denied()
    return tuple(sorted(fields))


@contextmanager
def _write(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class GrantStore:
    """Construct in a trusted workspace owner; the API adapter never gets the owner key."""

    def __init__(self, db, incarnation, owner_key, now=None):
        if not _matches(incarnation, _OPAQUE_ID):
            raise ValueError("Expected a valid owner-process incarnation.")
        self._db = db
        self._incarnation = incarnation
        self._owner_key = owner_key
        self._now = now or (lambda: int(time.time()))
        self._last_clock = None
        self._clock_failed = False
        with _write(self._db):
            self._db.execute(_DB)

    def _require_owner(self, key):
        if key is not self._owner_key:
            raise Denied()

    def _checked_now(self):
        # An unknown/reversed clock must not make an expired lease current.
        # Retire this instance's read/issue authority until owner restart.
        # Production still requires a suspend-inclusive clock and a new
        # owner incarnation after restart; this is not that qualification.
        try:
            now=self._now()
        except Exception:
            self._clock_failed=True
            raise Denied() from None
        if (self._clock_failed or type(now) is not int or not 0<=now<2**53-3600
                or self._last_clock is not None and now<self._last_clock):
            self._clock_failed=True
            raise Denied()
        self._last_clock=now
        return now

    def issue(self, key, principal, product, reference, fields, ttl):
        self._require_owner(key)
        if (
            not _matches(principal, _OPAQUE_ID) or not _matches(product, _OPAQUE_ID)
            or not _matches(reference, _REF) or type(ttl) is not int or not 1 <= ttl <= 3600
        ):
            raise Denied()
        fields = _fields(fields)
        ident, token = token_hex(16), token_hex(32)
        expires = self._checked_now() + ttl
        with _write(self._db):
            self._db.execute(
                "INSERT INTO local_grants VALUES (?,?,?,?,?,?,?,?,?,1,0)",
                (ident, sha256(token.encode()).hexdigest(), self._incarnation, principal, product,
                 "read_evidence", reference, json.dumps(fields), expires),
            )
        # Only the issuing owner receives the secret, once.
        return {"id": ident, "token": token, "expires": expires}

    def revoke(self, key, ident):
        self._require_owner(key)
        if not _matches(ident, _OPAQUE_ID):
            raise Denied()
        with _write(self._db):
            self._db.execute(
                """UPDATE local_grants SET revoked=1, generation=generation+1
                WHERE grant_id=? AND incarnation=? AND revoked=0""",
                (ident, self._incarnation),
            )

    def _load(self, token_hash, principal, product, operation, reference, fields):
        result = self._db.execute(
            """SELECT grant_id, incarnation, principal, product, operation, allowed_ref,
               fields, expires, generation, revoked FROM local_grants WHERE token_hash=?""",
            (token_hash,),
        ).fetchone()
        if result is None:
            raise Denied()
        ident, inc, who, scope, allowed, ref, allowed_fields, exp, epoch, revoked = result
        try:
            permitted=_fields(json.loads(allowed_fields))
        except (TypeError,ValueError,RecursionError):
            raise Denied() from None
        if (
            inc != self._incarnation or type(revoked) is not int or revoked!=0
            or type(exp) is not int or not 0<exp<2**53
            or type(epoch) is not int or not 1<=epoch<2**53
            or not _matches(ident,_OPAQUE_ID)
            or self._checked_now() >= exp or who != principal
            or scope != product or allowed != operation or ref != reference
            or not set(fields) <= set(permitted)
        ):
            raise Denied()
        return ReadLease(token_hash, ident, epoch, inc, who, scope, allowed, ref, fields, exp)

    def authorize(self, token, principal, product, operation, reference, fields):
        if (
            not _matches(token, _TOKEN) or not _matches(principal, _OPAQUE_ID)
            or not _matches(product, _OPAQUE_ID) or not _matches(reference, _REF)
            or operation != "read_evidence"
        ):
            raise Denied()
        return self._load(sha256(token.encode()).hexdigest(), principal, product, operation, reference, _fields(fields))

    def require_current(self, lease):
        """Confirm the exact owner lease immediately before an effect."""
        if not isinstance(lease, ReadLease):
            raise Denied()
        current = self._load(lease.token_hash, lease.principal, lease.product, lease.operation,
                             lease.reference, lease.fields)
        if current != lease:
            raise Denied()
        return current

    def deliver(self, lease, result):
        # The owner serializes the scoped projection against revocation. This
        # second check never implies a read already in flight was erased.
        current = self.require_current(lease)
        if (not isinstance(result, dict) or result.get("reference") != current.reference
                or any(name not in result for name in current.fields)):
            raise Denied()
        return {name: result[name] for name in current.fields}
