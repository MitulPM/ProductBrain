"""Owner-confirmed intent and one-use reservation, not host authentication or delivery.

The eventual serialized owner adapter must supply independently authenticated
recipient, project and active workspace data for each call. Never construct
a scope from a renderer path or host payload. No packet bytes leave here.
"""
from dataclasses import asdict, dataclass
import json
import re
from uuid import uuid4

from .approved_build_target import _digest
from .local_jobs import _transaction

_ID = re.compile(r"[a-f0-9]{32}\Z")
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_EFFECTS = {"stage-proposal", "deliver-reviewed-packet"}
_MAX_WINDOW = 5 * 60 * 1000


def _matched(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


@dataclass(frozen=True)
class AssignmentScope:
    workspace: str
    product: str
    draft: str
    case: str
    revision: int
    draft_receipt: str
    approval_receipt: str
    approval_version: int
    approval_selection: str
    packet_digest: str
    recipient: str
    project_fingerprint: str
    effect: str

    def document(self):
        ids = (self.workspace, self.product, self.draft, self.case, self.draft_receipt,
               self.approval_receipt, self.recipient)
        hashes = (self.approval_selection, self.packet_digest, self.project_fingerprint)
        if (not all(_matched(_ID, value) for value in ids)
                or not all(_matched(_DIGEST, value) for value in hashes)
                or not all(type(v) is int and 1 <= v < 2**53 for v in (self.revision, self.approval_version))
                or type(self.effect) is not str or self.effect not in _EFFECTS):
            raise ValueError("Incomplete assignment scope.")
        return asdict(self)


class RecipientAssignments:
    """One journal for an already selected owner workspace; testable without a host."""
    def __init__(self, db, clock):
        self.db, self.clock = db, clock
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        with _transaction(db):
            version = db.execute("PRAGMA user_version").fetchone()
            tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
            if version == (0,) and not tables:
                db.execute("""CREATE TABLE recipient_assignments (
                    id TEXT PRIMARY KEY, attempt TEXT NOT NULL UNIQUE, intent TEXT NOT NULL,
                    scope TEXT NOT NULL, expires INTEGER NOT NULL,
                    lifecycle TEXT NOT NULL CHECK(lifecycle IN('confirmed','reserved','withdrawn'))
                ) WITHOUT ROWID""")
                db.execute("PRAGMA user_version=1")
            elif version != (1,) or tables != [("recipient_assignments",)]:
                raise ValueError("Unknown assignment journal.")

    def prepare(self, scope, expires):
        """Prepare the exact owner choice. No journal write."""
        if not isinstance(scope, AssignmentScope):
            raise ValueError("Incomplete assignment scope.")
        now = self.clock()
        if type(expires) is not int or not now < expires <= now + _MAX_WINDOW:
            raise ValueError("Invalid assignment lifetime.")
        body = scope.document()
        return _digest({"kind":"recipient-assignment-v1", "scope":body, "expires":expires})

    def confirm(self, live, expires, *, choice, review_digest, attempt):
        digest = self.prepare(live, expires)
        if choice != "confirm-one-recipient-effect" or review_digest != digest or not _matched(_ID, attempt):
            raise ValueError("Explicit exact assignment choice required.")
        wire = json.dumps(live.document(), sort_keys=True, separators=(",", ":"))
        with _transaction(self.db):
            if self.clock() >= expires:
                raise ValueError("Assignment expired.")
            row = self.db.execute("SELECT id,intent,lifecycle FROM recipient_assignments WHERE attempt=?",
                                  (attempt,)).fetchone()
            if row is not None:
                if row[1] != digest:
                    raise ValueError("That attempt belongs to a different assignment.")
                return {"assignment":row[0], "state":row[2]}
            admission = uuid4().hex
            self.db.execute("INSERT INTO recipient_assignments VALUES (?,?,?,?,?,'confirmed')",
                            (admission,attempt,digest,wire,expires))
            return {"assignment":admission, "state":"confirmed"}

    def reserve(self, assignment, live):
        """Reserve once under an independently re-authenticated matching scope.

        Reservation never proves delivery. After a lost reply there is no
        second reservation; a later owner action must decide what to do.
        """
        if not _matched(_ID, assignment) or not isinstance(live, AssignmentScope):
            return {"state":"unavailable"}
        wire = json.dumps(live.document(), sort_keys=True, separators=(",", ":"))
        with _transaction(self.db):
            changed = self.db.execute("""UPDATE recipient_assignments SET lifecycle='reserved'
                WHERE id=? AND scope=? AND lifecycle='confirmed' AND expires>?""",
                (assignment,wire,self.clock())).rowcount
            return {"state":"reserved", "assignment":assignment} if changed==1 else {"state":"unavailable"}

    def withdraw(self, assignment, owner_workspace):
        """Withdraw before a reservation. Never imply an in-flight action was undone."""
        if not _matched(_ID, assignment) or not _matched(_ID, owner_workspace):
            return {"state":"unavailable"}
        with _transaction(self.db):
            row = self.db.execute("SELECT scope FROM recipient_assignments WHERE id=? AND lifecycle='confirmed'",
                                  (assignment,)).fetchone()
            if row is None or json.loads(row[0])["workspace"] != owner_workspace:
                return {"state":"unavailable"}
            self.db.execute("UPDATE recipient_assignments SET lifecycle='withdrawn' WHERE id=?", (assignment,))
            return {"state":"withdrawn"}


@dataclass(frozen=True)
class BoundRecipient:
    """Projection from a trusted local host adapter, not renderer IPC data."""
    recipient: str
    project_fingerprint: str
    effects: frozenset[str]


def resolve_assignment_scope(owner, drafts, packet_query, expected_packet_digest, recipient, effect):
    """Build the durable scope from current owner records, with no host effects.

    The recipient must already have been established by a real host adapter.
    This function does not authenticate it and is deliberately not an IPC op.
    """
    from .approval_owner import ApprovalOwner
    from .approved_build_target import active_identity
    from .check_review_owner import CheckReviewOwner
    from .draft_store import DraftStore
    from .local_implementation_packet import preview_implementation_packet

    if (not isinstance(owner, ApprovalOwner) or not isinstance(drafts, DraftStore)
            or not isinstance(recipient, BoundRecipient) or type(recipient.effects) is not frozenset
            or type(effect) is not str or effect not in _EFFECTS or effect not in recipient.effects
            or not _matched(_DIGEST, expected_packet_digest)):
        return None
    try:
        offered = preview_implementation_packet(owner, packet_query)
        if offered.get("state") != "implementation_packet" or offered["packet_digest"] != expected_packet_digest:
            return None
        resolved = CheckReviewOwner(owner)._resolve(packet_query["product"], packet_query["case_id"])
        workspace, product, case, receipt, version, selection = active_identity(resolved)
        if (receipt, version) != (packet_query["baseline_receipt"], packet_query["baseline_version"]):
            return None
        basis = resolved["selection"]["basis"]
        draft = drafts.read(product,basis["draft"])
        if (not draft or (draft["revision"],draft["receipt"]) != (basis["draft_revision"],basis["draft_receipt"])
                or draft["body"]["active_case"] != case):
            return None
        scope = AssignmentScope(workspace=workspace, product=product, draft=draft["draft"], case=case,
            revision=draft["revision"], draft_receipt=draft["receipt"], approval_receipt=receipt,
            approval_version=version, approval_selection=selection, packet_digest=offered["packet_digest"],
            recipient=recipient.recipient, project_fingerprint=recipient.project_fingerprint, effect=effect)
        scope.document()  # Refuse malformed local adapter projections, not just renderer payloads.
        return scope
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
