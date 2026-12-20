"""Fixed, disposable PRB-054 package replay. No path, proposal, or owner comes from CLI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

if __package__:
    from .grouped_approval import Binding, GroupedApproval, LiveProposal, OwnerGrant, ProposalCase, install_additive_schema
    from .review_attempt_journal import Attempt, Pin, ReviewScope
else:
    from grouped_approval import Binding, GroupedApproval, LiveProposal, OwnerGrant, ProposalCase, install_additive_schema
    from review_attempt_journal import Attempt, Pin, ReviewScope

_SCOPE = ReviewScope("disposable-workspace", "fixture-firline", "earlier-invites", "fixture-review", "fixture-epoch")
_BINDING = Binding(_SCOPE, "fixture-incarnation", 1)
_ROOTS = ("older-invites",)
_SELECTED = ("effective-date", "older-invites")
_OWNER = object()
_BASELINE = b"Earlier guests retain existing access.\r\n"
_PROTECTIONS = b"Existing paid editors stay protected. Guest comments must not add a paid seat."
_PAYLOAD = "Keep earlier invitations unchanged. •\r\n".encode("utf-8")


def _connection(path):
    db = sqlite3.connect(path, timeout=2)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _seed(db):
    install_additive_schema(db)
    with db:
        db.execute("""CREATE TABLE accepted_fixture (
                   slot INTEGER PRIMARY KEY CHECK(slot=1), generation INTEGER, baseline BLOB, protections BLOB,
                   proposal_case BLOB, receipt BLOB)""")
        db.execute("INSERT INTO accepted_fixture VALUES (1,1,?,?,?,?)",
                   (_BASELINE, _PROTECTIONS, _PAYLOAD, b"earlier-existing-receipt\x00"))


def _core(db, *, enabled=True):
    def authorize(current, credential, scope):
        if not current.in_transaction or credential is not _OWNER or scope != _SCOPE:
            return None
        generation, = current.execute("SELECT generation FROM accepted_fixture WHERE slot=1").fetchone()
        return OwnerGrant(replace(_BINDING,generation=generation), "fixture-owner", "local-fixture-grant",
                          True, True)

    def proposal(current, scope):
        if not current.in_transaction or scope != _SCOPE:
            return None
        generation, baseline, protections, raw = current.execute(
            "SELECT generation,baseline,protections,proposal_case FROM accepted_fixture WHERE slot=1").fetchone()
        return LiveProposal(replace(_BINDING,generation=generation), 10, "fixture-proposal", baseline, protections, (
            ProposalCase("older-invites", raw, ("effective-date",)),
            ProposalCase("effective-date", b"Do not retroactively change earlier scope."),
            ProposalCase("paid-editors", b"Paid editor permission.", disposition="protected"),
            ProposalCase("missing-outcome", b"No decision recorded.", disposition="unresolved"),
            ProposalCase("unrelated-policy", b"Do not include this case."),
        ))

    return GroupedApproval(db, authorize, proposal, enabled=enabled)


def _attempt(preview, ident):
    pin = preview["pin"]
    return Attempt(ident, _SCOPE, Pin(pin["revision"],pin["dependency"],pin["fingerprint"],tuple(pin["choices"])),
                   "apply-selected")


def _counts(db):
    revisions, = db.execute("SELECT COUNT(*) FROM grouped_review_revisions_v1").fetchone()
    receipts, = db.execute("SELECT COUNT(*) FROM grouped_review_receipts_v1").fetchone()
    return revisions, receipts


def _original(db):
    return db.execute("SELECT baseline,protections,proposal_case,receipt FROM accepted_fixture WHERE slot=1").fetchone()


def replay():
    """Report only booleans and counts; exact synthetic bodies/receipts stay in the disposable store."""
    with TemporaryDirectory(prefix="pb-grouped-review-") as root:
        accepted = Path(root) / "race.sqlite"
        rejected = Path(root) / "rollback.sqlite"
        with closing(_connection(accepted)) as db:
            _seed(db)
            plain = _original(db)
            core = _core(db)
            preview = core.preview(_OWNER, _BINDING, _ROOTS)
            first = _attempt(preview, "race-a")
            second = _attempt(preview, "race-b")
            with db:
                db.execute("UPDATE accepted_fixture SET proposal_case=?", (_PAYLOAD.replace(b"\r\n",b"\n"),))
            stale_bytes = core.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,first)["state"] == "stale_preview"
            with db:
                db.execute("UPDATE accepted_fixture SET proposal_case=?, generation=2", (_PAYLOAD,))
            stale_generation = core.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,first)["state"] == "stale_preview"
            with db:
                db.execute("UPDATE accepted_fixture SET generation=1")
            extra_denied = core.confirm(_OWNER,_BINDING,_ROOTS,(*_SELECTED,"unrelated-policy"),first)["state"] == "stale_preview"
            missing_denied = core.confirm(_OWNER,_BINDING,_ROOTS,_ROOTS,first)["state"] == "stale_preview"
            crossed = replace(first, scope=replace(_SCOPE, product="other-product"))
            crossed_denied = core.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,crossed)["state"] == "unavailable"
            denied_clean = _counts(db) == (0,0)
        barrier = Barrier(2)

        def contender(attempt):
            with closing(_connection(accepted)) as db:
                owner = _core(db)
                barrier.wait(timeout=2)
                return attempt, owner.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,attempt)

        with ThreadPoolExecutor(max_workers=2) as workers:
            pending = [workers.submit(contender, attempt) for attempt in (first,second)]
            results = [future.result(timeout=5) for future in pending]
        wins = [(attempt, result) for attempt,result in results if result["state"] == "recorded_group"]
        have_loser = sum(result["state"] == "already_recorded" for _,result in results) == 1
        exact_lookup, crossed_lookup, disabled, original_unchanged = (False,)*4
        with closing(_connection(accepted)) as db:
            committed = _counts(db)
            if len(wins) == 1:
                attempt, result = wins[0]
                readonly = _core(db, enabled=False)
                exact_lookup = readonly.lookup_receipt(_OWNER,attempt) == result
                crossed_lookup = readonly.lookup_receipt(_OWNER,replace(attempt,
                    scope=replace(_SCOPE, authorityEpoch="another-epoch")))["state"] == "unavailable"
                disabled = readonly.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,attempt)["state"] == "unavailable"
                original_unchanged = _original(db) == plain

        with closing(_connection(rejected)) as db:
            _seed(db)
            original = _original(db)
            with db:
                # The trigger proves a revision was inserted before aborting its receipt.
                db.execute("""CREATE TRIGGER injected_receipt_failure BEFORE INSERT ON grouped_review_receipts_v1
                    WHEN EXISTS(SELECT 1 FROM grouped_review_revisions_v1 WHERE revision=NEW.revision)
                    BEGIN SELECT RAISE(ABORT,'fixture failure after revision'); END""")
            owner = _core(db)
            failed = _attempt(owner.preview(_OWNER,_BINDING,_ROOTS), "rollback")
            injected = False
            try:
                owner.confirm(_OWNER,_BINDING,_ROOTS,_SELECTED,failed)
            except sqlite3.IntegrityError as error:
                injected = str(error) == "fixture failure after revision"
            rolled_back = _counts(db) == (0,0)
            unchanged_after_failure = _original(db) == original

    return {
        "state":"grouped_approval_replay", "fixture_only":True,
        "stale_bytes":stale_bytes, "stale_generation":stale_generation,
        "crossed_scope":crossed_denied and crossed_lookup, "extra_or_missing_case":extra_denied and missing_denied,
        "denied_no_effect":denied_clean, "single_winner":len(wins)==1 and have_loser and committed==(1,1),
        "rollback":injected and rolled_back, "exact_read_only_lookup":exact_lookup and disabled,
        "original_unchanged":original_unchanged and unchanged_after_failure,
    }
