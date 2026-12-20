"""Read and preserve one owner-selected run's trusted evaluation.

No renderer or agent can supply result booleans, observed counts, paths, build
time, permissions or coverage. Recording must call the existing read-only
evaluator with live approved scope and an independently admitted snapshot.
Historical receipts are not proof that a build remains current.
"""
from contextlib import contextmanager
import json
import sqlite3
from uuid import uuid4

if __package__:
    from .approved_build_target import _ID,_digest,_valid
    from .local_build_evaluation import verify_selected_build
else:
    from approved_build_target import _ID,_digest,_valid
    from local_build_evaluation import verify_selected_build


class BuildVerificationJournal:
    def __init__(self,db,*,live,admitted,clock):
        if not all(callable(x) for x in (live,admitted,clock)):
            raise ValueError("Use the trusted owner and collector boundary.")
        self.db,self.live,self.admitted,self.clock=db,live,admitted,clock
        with self._transaction():
            db.execute("""CREATE TABLE IF NOT EXISTS build_report_v1 (
                product TEXT NOT NULL, case_id TEXT NOT NULL, baseline TEXT NOT NULL,
                check_receipt TEXT NOT NULL, run TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE,
                recorded_at INTEGER NOT NULL, report TEXT NOT NULL, digest TEXT NOT NULL,
                PRIMARY KEY(product,case_id,baseline,check_receipt,run)) WITHOUT ROWID""")

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    @staticmethod
    def _require(selection):
        if type(selection) is not tuple or len(selection)!=5 or not all(_valid(_ID,item) for item in selection):
            raise ValueError("Select the same product, case, approval, check and independently observed run.")

    def record(self,selection,*,choice):
        self._require(selection)
        if choice!="record_observed_verification":
            raise ValueError("Select the measured run before recording a verification.")
        with self._transaction():
            # Read through trusted adapters at the point of recording, not a
            # display snapshot supplied by a browser.
            report=verify_selected_build(selection,live=self.live,admitted=self.admitted,now=self.clock)
            if report.get("state")!="build_evaluation":
                return {"state":"not_recorded"}
            digest=_digest(report)
            row=self.db.execute("""SELECT receipt,digest,recorded_at FROM build_report_v1
                WHERE product=? AND case_id=? AND baseline=? AND check_receipt=? AND run=?""",selection).fetchone()
            if row:
                if row[1]!=digest:
                    # Keep an earlier failed/missing result. A rerun needs new
                    # observed identity, not an update of the same target/run.
                    return {"state":"different_observation","receipt":row[0]}
                return {"state":"recorded","receipt":row[0],"recorded_at":row[2]}
            stamp=self.clock()
            if type(stamp) is not int or not 0<=stamp<2**53:
                raise ValueError("Invalid trusted verification time.")
            receipt=uuid4().hex
            self.db.execute("INSERT INTO build_report_v1 VALUES (?,?,?,?,?,?,?,?,?)",
                (*selection,receipt,stamp,json.dumps(report,sort_keys=True,separators=(",",":")),digest))
            return {"state":"recorded","receipt":receipt,"recorded_at":stamp}

    def read_current(self,selection):
        self._require(selection)
        row=self.db.execute("""SELECT receipt,recorded_at,report,digest FROM build_report_v1
                WHERE product=? AND case_id=? AND baseline=? AND check_receipt=? AND run=?""",selection).fetchone()
        if not row:
            return {"state":"unavailable"}
        try:
            report=json.loads(row[2])
            if _digest(report)!=row[3] or not self.live(selection):
                return {"state":"not_current"}
        except (ValueError,TypeError,OSError,sqlite3.Error):
            return {"state":"not_current"}
        # The immutable result describes that historical measurement, not
        # a fresh assertion that old observations are still eligible.
        return {"state":"recorded_verification","receipt":row[0],"recorded_at":row[1],
                "report":report,"freshly_verified":False}
