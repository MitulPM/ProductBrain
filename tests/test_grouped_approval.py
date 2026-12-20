"""PRB-054 uses disposable SQLite and a local fixture owner. No policy is written."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from engine.python.grouped_approval import (
    Binding, GroupedApproval, LiveProposal, OwnerGrant, ProposalCase, install_additive_schema,
)
from engine.python.review_attempt_journal import Attempt, Pin, ReviewScope

SCOPE = ReviewScope("fixture-workspace", "firline", "guest-access", "review-earlier", "owner-epoch")
BINDING = Binding(SCOPE, "incarnation-a", 3)
ROOTS = ("older-invites",)
SELECT = ("older-invites", "preserve-effective-date")
AUTHORITY = object()
CASE = b"Earlier invites: preserve previous access.\r\n"
DEP = "Validity starts at renewal. •".encode("utf-8")
PROTECTIONS = b"Paid editors keep access; guest comments cannot add a paid seat."


class GroupedApprovalTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "disposable.sqlite"
        self.db = self.connection()
        self.addCleanup(self.db.close)
        install_additive_schema(self.db)
        with self.db:
            self.db.execute("""CREATE TABLE fixture_owner (slot INT PRIMARY KEY, incarnation TEXT, generation INT,
                            grant_id TEXT, approved INT, history INT)""")
            self.db.execute("INSERT INTO fixture_owner VALUES (1,'incarnation-a',3,'grant-a',1,1)")
            self.db.execute("""CREATE TABLE fixture_proposal (slot INT PRIMARY KEY,
                   generation INT, revision INT, baseline BLOB, protected BLOB, selected_case BLOB, prerequisite BLOB)""")
            self.db.execute("INSERT INTO fixture_proposal VALUES (1,3,9,?,?,?,?)",
                            (b"Existing company decision.", PROTECTIONS, CASE, DEP))

    def connection(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def app(self, db=None, *, enabled=True, extra=()):
        def authorize(conn, credential, supplied):
            self.assertTrue(conn.in_transaction)
            if credential is not AUTHORITY or supplied != SCOPE:
                return None
            incarnation, generation, grant_id, confirm, read = conn.execute(
                "SELECT incarnation,generation,grant_id,approved,history FROM fixture_owner").fetchone()
            return OwnerGrant(Binding(supplied, incarnation, generation), "owner", grant_id, bool(read), bool(confirm))

        def live(conn, supplied):
            self.assertTrue(conn.in_transaction)
            if supplied != SCOPE:
                self.fail("unauthorized scope reached data loader")
            generation, revision, baseline, protections, value, dependency = conn.execute(
                "SELECT generation,revision,baseline,protected,selected_case,prerequisite FROM fixture_proposal").fetchone()
            cases = (
                ProposalCase("older-invites", value, ("preserve-effective-date",)),
                ProposalCase("preserve-effective-date", dependency),
                ProposalCase("paid-editors", b"existing rights", disposition="protected"),
                ProposalCase("offline-case", b"cannot evaluate", disposition="unresolved"),
                ProposalCase("later-billing", b"unrelated new policy"),
            ) + extra
            return LiveProposal(Binding(SCOPE, "incarnation-a", generation), revision, "proposal-9",
                                baseline, protections, cases)
        return GroupedApproval(db or self.db, authorize, live, enabled=enabled)

    @staticmethod
    def attempt(preview, ident="attempt-a", scope=SCOPE):
        wire = preview["pin"]
        pin = Pin(wire["revision"], wire["dependency"], wire["fingerprint"], tuple(wire["choices"]))
        return Attempt(ident, scope, pin, "apply-selected")

    def counts(self):
        return tuple(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                     for table in ("grouped_review_revisions_v1", "grouped_review_receipts_v1"))

    def test_exact_transitive_selection_contains_no_unrelated_or_protected_cases(self):
        app = self.app()
        preview = app.preview(AUTHORITY, BINDING, ROOTS)
        self.assertEqual(preview["state"], "preview")
        self.assertEqual(preview["selected"], list(SELECT))
        self.assertEqual(preview["pin"]["choices"], ["apply-selected"])
        self.assertEqual([b64decode(row["bytes_b64"]) for row in preview["preview"]["selected"]], [CASE, DEP])
        self.assertEqual(b64decode(preview["preview"]["protection_bytes_b64"]), PROTECTIONS)
        self.assertEqual(self.counts(), (0,0))  # Preview alone never records an effect.
        attempt = self.attempt(preview)
        for selection in (ROOTS, (*SELECT,"later-billing"), (*SELECT,"paid-editors"), (*SELECT,"offline-case")):
            self.assertEqual(app.confirm(AUTHORITY,BINDING,ROOTS,selection,attempt), {"state":"stale_preview"})
        recorded = app.confirm(AUTHORITY, BINDING, ROOTS, SELECT, attempt)
        self.assertEqual(recorded["state"], "recorded_group")
        self.assertEqual(self.counts(), (1,1))
        self.assertEqual(app.confirm(AUTHORITY, BINDING, ROOTS, SELECT, attempt), recorded)
        self.assertEqual(app.preview(AUTHORITY,BINDING,("offline-case",))["state"], "blocked")
        self.assertEqual(app.confirm(AUTHORITY, BINDING, ROOTS, SELECT, self.attempt(preview,"again")),
                         {"state":"already_recorded"})

    def test_multi_hop_missing_cycle_and_declined_dependencies_fail_closed(self):
        app = self.app(extra=(
            ProposalCase("middle", b"next", ("older-invites",)),
            ProposalCase("first", b"top", ("middle",)),
            ProposalCase("cycle-a", b"a", ("cycle-b",)), ProposalCase("cycle-b", b"b", ("cycle-a",)),
            ProposalCase("requires-missing", b"missing", ("not-present",)),
            ProposalCase("declined-alt", b"not accepted yet", disposition="declined"),
            ProposalCase("requires-declined", b"dependency rejected", ("declined-alt",)),
        ))
        self.assertEqual(app.preview(AUTHORITY,BINDING,("first",))["selected"],
                         ["first","middle","older-invites","preserve-effective-date"])
        for root in ("cycle-a", "requires-missing", "requires-declined", "paid-editors"):
            self.assertEqual(app.preview(AUTHORITY,BINDING,(root,)), {"state":"blocked"})
        self.assertEqual(self.counts(), (0,0))

    def test_selected_byte_baseline_incarnation_generation_grant_changes_invalidate(self):
        app = self.app()
        attempt = self.attempt(app.preview(AUTHORITY,BINDING,ROOTS))
        changes = (
            ("UPDATE fixture_proposal SET selected_case=?", (CASE.replace(b"\r\n",b"\n"),),
             "UPDATE fixture_proposal SET selected_case=?", (CASE,)),
            ("UPDATE fixture_proposal SET prerequisite=?", (DEP+b"!",),
             "UPDATE fixture_proposal SET prerequisite=?", (DEP,)),
            ("UPDATE fixture_proposal SET baseline=?", (b"changed baseline",),
             "UPDATE fixture_proposal SET baseline=?", (b"Existing company decision.",)),
            ("UPDATE fixture_proposal SET protected=?", (b"changed controls",),
             "UPDATE fixture_proposal SET protected=?", (PROTECTIONS,)),
            ("UPDATE fixture_owner SET incarnation='other'", (),
             "UPDATE fixture_owner SET incarnation='incarnation-a'", ()),
            ("UPDATE fixture_owner SET generation=4", (),
             "UPDATE fixture_owner SET generation=3", ()),
            ("UPDATE fixture_owner SET grant_id='revoked-grant'", (),
             "UPDATE fixture_owner SET grant_id='grant-a'", ()),
            ("UPDATE fixture_owner SET approved=0", (),
             "UPDATE fixture_owner SET approved=1", ()),
        )
        for changed,args,restore,restore_args in changes:
            with self.subTest(changed=changed):
                with closing(self.connection()) as competitor, competitor:
                    competitor.execute(changed,args)
                self.assertEqual(app.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt), {"state":"stale_preview"})
                self.assertEqual(self.counts(), (0,0))
                with self.db:
                    self.db.execute(restore,restore_args)
        self.assertEqual(app.confirm(object(),BINDING,ROOTS,SELECT,attempt), {"state":"stale_preview"})

    def test_two_racing_confirmations_only_write_one_revision_and_receipt(self):
        preview = self.app().preview(AUTHORITY,BINDING,ROOTS)
        barrier = Barrier(2)
        def worker(ident):
            db = self.connection()
            try:
                app = self.app(db)
                attempt = self.attempt(preview, ident)
                barrier.wait(timeout=2)
                return app.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt)["state"]
            finally:
                db.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            threads = [pool.submit(worker, ident) for ident in ("one","two")]
            states = sorted(task.result(timeout=6) for task in threads)
        self.assertEqual(states, ["already_recorded","recorded_group"])
        self.assertEqual(self.counts(), (1,1))

    def test_failed_receipt_insert_rolls_back_revision_and_can_retry(self):
        app = self.app()
        attempt = self.attempt(app.preview(AUTHORITY,BINDING,ROOTS))
        with self.db:
            self.db.execute("""CREATE TRIGGER fail_grouped_receipt BEFORE INSERT ON grouped_review_receipts_v1
                            BEGIN SELECT RAISE(ABORT,'fixture after revision insert'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError,"after revision insert"):
            app.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt)
        self.assertEqual(self.counts(), (0,0))
        with self.db:
            self.db.execute("DROP TRIGGER fail_grouped_receipt")
        self.assertEqual(app.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt)["state"],"recorded_group")
        self.assertEqual(self.counts(), (1,1))

    def test_disabled_read_only_recovery_scope_and_crossed_replay(self):
        app = self.app()
        attempt = self.attempt(app.preview(AUTHORITY,BINDING,ROOTS))
        stored = app.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt)
        recovery = self.app(enabled=False)
        self.assertFalse(recovery.preview(AUTHORITY,BINDING,ROOTS)["confirmation_enabled"])
        self.assertEqual(recovery.confirm(AUTHORITY,BINDING,ROOTS,SELECT,attempt), {"state":"unavailable"})
        self.assertEqual(recovery.lookup_receipt(AUTHORITY,attempt),stored)
        reopened = self.connection()
        self.addCleanup(reopened.close)
        self.assertEqual(self.app(reopened,enabled=False).lookup_receipt(AUTHORITY,attempt),stored)
        for cross in (replace(SCOPE, product="other"), replace(SCOPE, authorityEpoch="retired"),
                      replace(SCOPE, workspace="other"), replace(SCOPE, subject="different")):
            self.assertEqual(recovery.lookup_receipt(AUTHORITY,replace(attempt,scope=cross)), {"state":"unavailable"})
        self.assertEqual(recovery.lookup_receipt(AUTHORITY,replace(attempt,pin=replace(attempt.pin,revision=100))),
                         {"state":"unavailable"})
        with self.db:
            self.db.execute("UPDATE fixture_owner SET approved=0,history=0")
        self.assertEqual(recovery.lookup_receipt(AUTHORITY,attempt), {"state":"unavailable"})
        with self.db:
            self.db.execute("UPDATE fixture_owner SET approved=0,history=1")
            self.db.execute("UPDATE grouped_review_revisions_v1 SET envelope=?", (b"changed bytes",))
        self.assertEqual(recovery.lookup_receipt(AUTHORITY,attempt), {"state":"unavailable"})

    def test_additive_installation_keeps_existing_database_versions_and_tables(self):
        with closing(sqlite3.connect(":memory:")) as db:
            with db:
                db.execute("CREATE TABLE existing_contract (body BLOB NOT NULL)")
                db.execute("INSERT INTO existing_contract VALUES (?)", (b"legacy in place",))
                db.execute("PRAGMA user_version=17")
            install_additive_schema(db)
            install_additive_schema(db)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (17,))
            self.assertEqual(db.execute("SELECT body FROM existing_contract").fetchone(), (b"legacy in place",))

if __name__ == "__main__":
    unittest.main()
