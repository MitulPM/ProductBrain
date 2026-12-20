"""Private typed check journal for an already authenticated local owner.

Not a public IPC action. The owner serializes calls with approval/evidence
changes and supplies its trusted current-approval resolver. Own standalone
database only; no product schema or evidence/build admission here.
"""
from contextlib import contextmanager
import hmac
from uuid import uuid4

if __package__:
    from .approved_build_target import ReviewedChecks, active_identity, _digest, _ID, _SHA, _valid
else:
    from approved_build_target import ReviewedChecks, active_identity, _digest, _ID, _SHA, _valid


class ReviewedCheckStore:
    def __init__(self, db, *, owner, resolve_current, read_only=False):
        if not _valid(_ID, owner) or not callable(resolve_current):
            raise ValueError("Authenticated owner and live resolver required.")
        self.db, self.owner, self.resolve_current = db, owner, resolve_current
        if read_only:
            return
        with self._transaction():
            db.execute("""CREATE TABLE IF NOT EXISTS reviewed_checks_v1 (
                owner TEXT NOT NULL, attempt TEXT NOT NULL, binding TEXT NOT NULL,
                review_digest TEXT NOT NULL, check_receipt TEXT NOT NULL UNIQUE,
                expected_comment INTEGER NOT NULL CHECK(expected_comment IN (0,1)),
                expected_seats INTEGER NOT NULL CHECK(expected_seats BETWEEN 0 AND 999999),
                PRIMARY KEY(owner, attempt), UNIQUE(owner, binding, review_digest)
            )""")

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _binding(self, product, case, baseline_receipt):
        if not all(_valid(_ID, x) for x in (product, case, baseline_receipt)):
            raise ValueError("Exact baseline selection required.")
        accepted = self.resolve_current(product, case)
        workspace, actual_product, actual_case, receipt, version, selection = active_identity(accepted)
        if (actual_product, actual_case, receipt) != (product, case, baseline_receipt):
            raise ValueError("Review no longer binds the active baseline.")
        identity = (receipt, version, selection)
        return _digest(["reviewed-check-binding-v1", self.owner, workspace, product, case, *identity]), identity

    def _prepared(self, product, case, baseline_receipt, *, expected_comment, expected_seats):
        binding, identity = self._binding(product, case, baseline_receipt)
        ReviewedChecks(*identity, "0"*32, expected_seats, expected_comment)
        digest = _digest(["reviewed-check-preview-v1", binding, expected_comment, expected_seats])
        return binding, identity, digest

    def prepare(self, product, case, baseline_receipt, *, expected_comment, expected_seats):
        _, identity, digest = self._prepared(product, case, baseline_receipt,
            expected_comment=expected_comment, expected_seats=expected_seats)
        return {"state":"review_required", "review_digest":digest, "baseline_receipt":identity[0],
                "baseline_version":identity[1], "selection_digest":identity[2],
                "expected_comment":expected_comment, "expected_seats":expected_seats}

    def approve(self, product, case, baseline_receipt, *, choice, attempt, review_digest,
                expected_comment, expected_seats):
        if choice != "approve_checks" or not _valid(_ID, attempt) or not _valid(_SHA, review_digest):
            raise ValueError("Explicit exact check review required.")
        with self._transaction():
            binding, identity, digest = self._prepared(product, case, baseline_receipt,
                expected_comment=expected_comment, expected_seats=expected_seats)
            if not hmac.compare_digest(digest, review_digest):
                raise ValueError("Check review changed.")
            row = self.db.execute("""SELECT binding,review_digest,check_receipt FROM reviewed_checks_v1
                WHERE owner=? AND attempt=?""", (self.owner, attempt)).fetchone()
            if row is not None:
                if row[:2] != (binding, digest):
                    raise ValueError("Attempt belongs to another check review.")
                return ReviewedChecks(*identity, row[2], expected_seats, expected_comment)
            if self.db.execute("""SELECT 1 FROM reviewed_checks_v1
                WHERE owner=? AND binding=? AND review_digest=?""", (self.owner,binding,digest)).fetchone():
                raise ValueError("Exact check already reviewed; recover its original attempt.")
            check_receipt = uuid4().hex
            self.db.execute("INSERT INTO reviewed_checks_v1 VALUES (?,?,?,?,?,?,?)",
                           (self.owner, attempt, binding, digest, check_receipt,
                            int(expected_comment), expected_seats))
            return ReviewedChecks(*identity, check_receipt, expected_seats, expected_comment)

    def read_one(self, product, case, baseline_receipt):
        """Never auto-select between multiple different reviewed expectations."""
        binding,_=self._binding(product,case,baseline_receipt)
        rows=self.db.execute("""SELECT check_receipt FROM reviewed_checks_v1
            WHERE owner=? AND binding=? ORDER BY rowid LIMIT 2""",(self.owner,binding)).fetchall()
        return self.read(product,case,baseline_receipt,rows[0][0]) if len(rows)==1 else None

    def read(self, product, case, baseline_receipt, check_receipt):
        if not _valid(_ID, check_receipt):
            raise ValueError("Exact check receipt required.")
        binding, identity = self._binding(product, case, baseline_receipt)
        row = self.db.execute("""SELECT expected_seats,expected_comment,review_digest FROM reviewed_checks_v1
            WHERE owner=? AND binding=? AND check_receipt=?""", (self.owner,binding,check_receipt)).fetchone()
        if row is None:
            return None
        seats, comment, digest = row
        if digest != _digest(["reviewed-check-preview-v1", binding, bool(comment), seats]):
            raise ValueError("Recorded check no longer matches its review.")
        return ReviewedChecks(*identity, check_receipt, seats, bool(comment))
