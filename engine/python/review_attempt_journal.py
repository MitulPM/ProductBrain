"""Local attempt intents, not approvals. Never infer a terminal result from missing data."""

from dataclasses import asdict, dataclass
import json
import re
import sqlite3

_ID = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z")


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


@dataclass(frozen=True)
class ReviewScope:
    workspace: str
    product: str
    subject: str
    reviewId: str
    authorityEpoch: str

    def __post_init__(self):
        if not all(map(_id, asdict(self).values())):
            raise ValueError("Exact review scope required.")

    @property
    def logical(self):
        return (self.workspace, self.product, self.subject, self.reviewId)


@dataclass(frozen=True)
class Pin:
    revision: int
    dependency: str
    fingerprint: str
    choices: tuple[str, ...]

    def __post_init__(self):
        if (type(self.revision) is not int or not 0 < self.revision < 2**53
                or not _id(self.dependency) or not _id(self.fingerprint)
                or not isinstance(self.choices, tuple) or not 1 <= len(self.choices) <= 32
                or not all(map(_id, self.choices)) or len(set(self.choices)) != len(self.choices)):
            raise ValueError("An exact preview pin is required.")


@dataclass(frozen=True)
class Attempt:
    id: str
    scope: ReviewScope
    pin: Pin
    choice: str

    def __post_init__(self):
        if (not _id(self.id) or not isinstance(self.scope, ReviewScope) or not isinstance(self.pin, Pin)
                or self.choice not in self.pin.choices):
            raise ValueError("An exact attempt is required.")


@dataclass(frozen=True)
class Terminal:
    """Produced only by a backend fenced against later execution of this same attempt.

    closed_no_write means the backend durably closed that exact attempt before any
    effect, preventing a delayed request from ever performing it. This guarantee
    cannot be produced by an HTTP timeout, client cancellation, or missing receipt.
    """

    attempt: Attempt
    status: str
    receipt: str | None = None

    def __post_init__(self):
        if not isinstance(self.attempt, Attempt) or self.status not in ("recorded", "closed_no_write"):
            raise ValueError("A terminal backend witness is required.")
        if (self.status == "recorded" and not _id(self.receipt)) or (
                self.status == "closed_no_write" and self.receipt is not None):
            raise ValueError("Incompatible backend result.")


_UNKNOWN = {"state":"unknown"}


class ReviewAttemptJournal:
    """Trusted client-to-backend contract. This journal cannot grant submit authority.

    Only 'reserved' permits proceeding to an independent service authorization and
    its own idempotent mutation fence. The service must persist a result atomically
    with any eventual approval; supplying that service is outside this module.
    """

    def __init__(self, db: sqlite3.Connection, owner, terminal_lookup):
        if owner is None or not callable(terminal_lookup):
            raise ValueError("Expected a trusted owner adapter.")
        self.db, self._owner, self._terminal_lookup = db, owner, terminal_lookup
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS review_attempt_intent (
                workspace TEXT NOT NULL, product TEXT NOT NULL, subject TEXT NOT NULL, review TEXT NOT NULL,
                id TEXT NOT NULL PRIMARY KEY, exact TEXT NOT NULL,
                terminal TEXT, receipt TEXT)""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS review_attempt_one_pending
                ON review_attempt_intent (workspace,product,subject,review) WHERE terminal IS NULL""")

    def _find(self, ident):
        return self.db.execute("SELECT exact,terminal,receipt FROM review_attempt_intent WHERE id=?", (ident,)).fetchone()

    @staticmethod
    def _wire(attempt):
        return json.dumps(asdict(attempt), sort_keys=True, separators=(",", ":"))

    def reserve(self, authority, attempt):
        if authority is not self._owner or not isinstance(attempt, Attempt):
            return _UNKNOWN.copy()
        exact = self._wire(attempt)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self._find(attempt.id)
            if existing is not None:
                if existing[0] != exact:
                    return {"state":"locked"}
                return {"state":"lookup_required"}  # Never authorize a second send.
            query = """SELECT 1 FROM review_attempt_intent
                      WHERE workspace=? AND product=? AND subject=? AND review=?
                      AND (terminal IS NULL OR terminal='recorded')"""
            if self.db.execute(query, attempt.scope.logical).fetchone() is not None:
                return {"state":"lookup_required"}
            self.db.execute("INSERT INTO review_attempt_intent VALUES (?,?,?,?,?,?,NULL,NULL)",
                            (*attempt.scope.logical, attempt.id, exact))
        return {"state":"reserved"}

    def pending(self, authority, scope):
        if authority is not self._owner or not isinstance(scope, ReviewScope):
            return {"state":"locked"}
        row = self.db.execute("""SELECT exact FROM review_attempt_intent WHERE workspace=? AND product=?
                              AND subject=? AND review=? AND terminal IS NULL""", scope.logical).fetchone()
        if row is None:
            return {"state":"none"}
        value = json.loads(row[0])
        if value["scope"] != asdict(scope):
            return {"state":"locked"}  # No disclosure across authority epochs.
        return {"state":"pending", "attempt":value}

    def lookup(self, authority, attempt):
        if authority is not self._owner or not isinstance(attempt, Attempt):
            return _UNKNOWN.copy()
        exact = self._wire(attempt)
        row = self._find(attempt.id)
        if row is None or row[0] != exact:
            return _UNKNOWN.copy()
        if row[1] is None:
            try:
                terminal = self._terminal_lookup(attempt)
            except (OSError, sqlite3.Error):
                return _UNKNOWN.copy()
            if not isinstance(terminal, Terminal) or terminal.attempt != attempt:
                return _UNKNOWN.copy()
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.execute("""UPDATE review_attempt_intent SET terminal=?,receipt=?
                    WHERE id=? AND exact=? AND terminal IS NULL""",
                    (terminal.status, terminal.receipt, attempt.id, exact))
                row = self._find(attempt.id)
        payload = json.loads(exact)
        if row[1] == "recorded":
            return {"state":"recorded", "receipt":{"id":row[2], "attempt":payload}}
        if row[1] == "closed_no_write":
            return {"state":"closed_no_write", "attempt":payload}
        return _UNKNOWN.copy()
