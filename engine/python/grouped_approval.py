"""Isolated grouped-review journal. Not registered as an ordinary approval writer."""

from base64 import b64encode
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re

if __package__:
    from .review_attempt_journal import Attempt, ReviewScope
else:
    from review_attempt_journal import Attempt, ReviewScope

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
_MAX_CASES = 64
_MAX_SELECTED_BYTES = 96 * 1024
_CHOICE = "apply-selected"
_UNAVAILABLE = {"state": "unavailable"}
_STALE = {"state": "stale_preview"}

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS grouped_review_revisions_v1 (
        revision TEXT PRIMARY KEY, workspace TEXT NOT NULL, product TEXT NOT NULL,
        subject TEXT NOT NULL, review TEXT NOT NULL, envelope BLOB NOT NULL,
        UNIQUE(workspace,product,subject,review))""",
    """CREATE TABLE IF NOT EXISTS grouped_review_receipts_v1 (
        attempt TEXT PRIMARY KEY, revision TEXT NOT NULL UNIQUE,
        owner TEXT NOT NULL, grant_id TEXT NOT NULL, authority_epoch TEXT NOT NULL,
        incarnation TEXT NOT NULL, generation INTEGER NOT NULL, receipt TEXT NOT NULL UNIQUE,
        FOREIGN KEY(revision) REFERENCES grouped_review_revisions_v1(revision))""",
)


def install_additive_schema(db):
    """Explicit development/fixture step. Live schema adoption needs separate governance."""
    if db.in_transaction:
        raise ValueError("Schema changes require a separate transaction.")
    db.execute("PRAGMA foreign_keys=ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        for statement in SCHEMA:
            db.execute(statement)


def _key(value):
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _ids(values, *, minimum=0):
    return (isinstance(values, tuple) and minimum <= len(values) <= _MAX_CASES
            and all(map(_key, values)) and len(set(values)) == len(values))


def _uint(value, *, minimum=0):
    return type(value) is int and minimum <= value < 2**53


def _bytes(value, *, maximum=_MAX_SELECTED_BYTES):
    return isinstance(value, bytes) and 1 <= len(value) <= maximum


def _wire(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def _hash(value):
    return sha256(value).hexdigest()


@dataclass(frozen=True)
class ProposalCase:
    id: str
    payload: bytes
    requires: tuple[str, ...] = ()
    disposition: str = "selectable"

    def __post_init__(self):
        if (not _key(self.id) or not _bytes(self.payload) or not _ids(self.requires) or self.id in self.requires
                or self.disposition not in ("selectable", "blocked", "protected", "unresolved", "deferred", "declined")):
            raise ValueError("A bounded case and explicit disposition are required.")


@dataclass(frozen=True)
class Binding:
    scope: ReviewScope
    incarnation: str
    generation: int

    def __post_init__(self):
        if (not isinstance(self.scope, ReviewScope) or not _key(self.incarnation)
                or not _uint(self.generation, minimum=1)):
            raise ValueError("Exact workspace binding required.")


@dataclass(frozen=True)
class OwnerGrant:
    binding: Binding
    owner: str
    grant_id: str
    read_allowed: bool
    confirm_allowed: bool

    def __post_init__(self):
        if (not isinstance(self.binding, Binding) or not _key(self.owner) or not _key(self.grant_id)
                or type(self.read_allowed) is not bool or type(self.confirm_allowed) is not bool
                or (self.confirm_allowed and not self.read_allowed)):
            raise ValueError("An explicit owner grant is required.")


@dataclass(frozen=True)
class LiveProposal:
    binding: Binding
    revision: int
    proposal_revision: str
    baseline_bytes: bytes
    protection_bytes: bytes
    cases: tuple[ProposalCase, ...]

    def __post_init__(self):
        if (not isinstance(self.binding, Binding) or not _uint(self.revision, minimum=1)
                or not _key(self.proposal_revision) or not _bytes(self.baseline_bytes) or not _bytes(self.protection_bytes)
                or not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= _MAX_CASES
                or not all(isinstance(case, ProposalCase) for case in self.cases)
                or len({case.id for case in self.cases}) != len(self.cases)):
            raise ValueError("An exact scoped proposal with protections is required.")


def _selected(cases, roots):
    indexed = {case.id:case for case in cases}
    open_ids, closed = set(), set()

    def walk(key):
        if key in closed:
            return
        if key in open_ids or key not in indexed or indexed[key].disposition != "selectable":
            raise ValueError("Dependency closure is unresolved.")
        open_ids.add(key)
        for dependency in indexed[key].requires:
            walk(dependency)
        open_ids.remove(key)
        closed.add(key)

    for key in roots:
        walk(key)
    rows = tuple(indexed[key] for key in sorted(closed))
    if sum(len(case.payload) for case in rows) > _MAX_SELECTED_BYTES:
        raise ValueError("Selected content is too large.")
    return rows


class GroupedApproval:
    """Only trusted local owner adapters may construct this disabled-by-default boundary.

    authorize(db, credential, scope) and live(db, scope) must resolve current
    authority and source records in this same SQLite snapshot, never from caller
    payload, cached projections, other connections or clocks alone. Callers
    attest authorized shape and authoritative protections before providing rows.
    This boundary writes only the additive grouped review journal, not policy.
    """

    def __init__(self, db, authorize, live, *, enabled=False):
        if (not callable(authorize) or not callable(live) or type(enabled) is not bool
                or not db.execute("PRAGMA foreign_keys").fetchone()[0]):
            raise ValueError("An isolated verified owner adapter is required.")
        self.db, self._authorize, self._live, self.enabled = db, authorize, live, enabled

    def _proposal(self, credential, binding, roots, *, confirming):
        grant = self._authorize(self.db, credential, binding.scope)
        if (not isinstance(grant, OwnerGrant) or grant.binding != binding or not grant.read_allowed
                or (confirming and not grant.confirm_allowed)):
            return None
        live = self._live(self.db, binding.scope)
        if not isinstance(live, LiveProposal) or live.binding != binding:
            return None
        rows = _selected(live.cases, roots)
        prerequisites = {
            "protection": _hash(live.protection_bytes),
            "cases": {case.id: sorted(case.requires) for case in rows},
        }
        dependency = _hash(_wire(prerequisites))
        envelope = {
            "version": 1, "binding": asdict(binding), "owner": grant.owner, "grant": grant.grant_id,
            "base_revision": live.revision, "base_digest": _hash(live.baseline_bytes),
            "proposal_revision": live.proposal_revision, "dependency": dependency,
            "protection_bytes_b64": b64encode(live.protection_bytes).decode("ascii"), "roots": sorted(roots),
            "selected": [
                {"id":case.id, "requires":sorted(case.requires), "bytes_b64":b64encode(case.payload).decode("ascii")}
                for case in rows
            ],
        }
        return (grant, live, rows, envelope, _hash(_wire(envelope)))

    def preview(self, credential, binding, roots):
        if not isinstance(binding, Binding) or not _ids(roots, minimum=1):
            return _UNAVAILABLE.copy()
        with self.db:
            self.db.execute("BEGIN")
            try:
                current = self._proposal(credential, binding, roots, confirming=False)
            except ValueError:
                return {"state":"blocked"}
            if current is None:
                return _UNAVAILABLE.copy()
            grant, live, rows, envelope, fingerprint = current
            return {"state":"preview", "confirmation_enabled":self.enabled and grant.confirm_allowed,
                    "preview":envelope, "selected":[case.id for case in rows],
                    "pin":{"revision":live.revision, "dependency":envelope["dependency"],
                           "fingerprint":fingerprint, "choices":[_CHOICE]}}

    def confirm(self, credential, binding, roots, selected, attempt):
        if (not self.enabled or not isinstance(binding, Binding) or not isinstance(attempt, Attempt)
                or attempt.scope != binding.scope or attempt.choice != _CHOICE or attempt.pin.choices != (_CHOICE,)
                or not _ids(roots, minimum=1) or not _ids(selected, minimum=1)):
            return _UNAVAILABLE.copy()

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                current = self._proposal(credential, binding, roots, confirming=True)
            except ValueError:
                return _STALE.copy()
            if current is None:
                return _STALE.copy()
            grant, live, rows, envelope, fingerprint = current
            if (sorted(selected) != [case.id for case in rows] or attempt.pin.revision != live.revision
                    or attempt.pin.dependency != envelope["dependency"] or attempt.pin.fingerprint != fingerprint):
                return _STALE.copy()

            scope = binding.scope
            existing = self._stored_attempt(attempt.id)
            if existing is not None:
                receipt = self._validated_receipt(existing, scope, grant, attempt)
                return receipt or _STALE.copy()
            logical = (scope.workspace, scope.product, scope.subject, scope.reviewId)
            if self.db.execute("""SELECT 1 FROM grouped_review_revisions_v1
                    WHERE workspace=? AND product=? AND subject=? AND review=?""", logical).fetchone() is not None:
                return {"state":"already_recorded"}

            body = _wire(envelope)
            revision = _hash(_wire({"attempt":attempt.id, "envelope":fingerprint}))
            receipt = _hash(_wire({"revision":revision, "attempt":asdict(attempt), "envelope":fingerprint}))
            self.db.execute("INSERT INTO grouped_review_revisions_v1 VALUES (?,?,?,?,?,?)",
                            (revision, *logical, body))
            self.db.execute("INSERT INTO grouped_review_receipts_v1 VALUES (?,?,?,?,?,?,?,?)",
                            (attempt.id, revision, grant.owner, grant.grant_id, scope.authorityEpoch,
                             binding.incarnation, binding.generation, receipt))
        return {"state":"recorded_group", "revision":revision, "receipt":{"id":receipt, "attempt":asdict(attempt)}}

    def lookup_receipt(self, credential, attempt):
        """Read exact prior receipt even when action is disabled; do not disclose other scopes."""
        if not isinstance(attempt, Attempt):
            return _UNAVAILABLE.copy()
        with self.db:
            self.db.execute("BEGIN")
            grant = self._authorize(self.db, credential, attempt.scope)
            if not isinstance(grant, OwnerGrant) or not grant.read_allowed or grant.binding.scope != attempt.scope:
                return _UNAVAILABLE.copy()
            stored = self._stored_attempt(attempt.id)
            if stored is None:
                return _UNAVAILABLE.copy()
            return self._validated_receipt(stored, attempt.scope, grant, attempt, reading=True) or _UNAVAILABLE.copy()

    def _stored_attempt(self, ident):
        return self.db.execute("""SELECT r.revision,p.workspace,p.product,p.subject,p.review,p.envelope,
            r.owner,r.grant_id,r.authority_epoch,r.incarnation,r.generation,r.receipt
            FROM grouped_review_receipts_v1 r JOIN grouped_review_revisions_v1 p ON r.revision=p.revision
            WHERE r.attempt=?""", (ident,)).fetchone()

    @staticmethod
    def _validated_receipt(stored, scope, grant, attempt, *, reading=False):
        (revision, workspace, product, subject, review, body, owner, grant_id, epoch,
         incarnation, generation, receipt) = stored
        if ((workspace,product,subject,review,epoch) != (scope.workspace,scope.product,scope.subject,scope.reviewId,
                scope.authorityEpoch) or owner != grant.owner or grant_id != grant.grant_id
                or incarnation != grant.binding.incarnation or (not reading and generation != grant.binding.generation)):
            return None
        envelope = _hash(body) if isinstance(body, bytes) else None
        expected_revision = _hash(_wire({"attempt":attempt.id, "envelope":envelope}))
        expected_receipt = _hash(_wire({"revision":revision, "attempt":asdict(attempt), "envelope":envelope}))
        if attempt.pin.fingerprint != envelope or (revision, receipt) != (expected_revision, expected_receipt):
            return None
        return {"state":"recorded_group", "revision":revision, "receipt":{"id":receipt, "attempt":asdict(attempt)}}
