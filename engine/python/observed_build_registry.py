"""Exact registry of owner-selected runs identified by a trusted local runner.

Registration is deliberately not exposed to the renderer. The configured
runner resolver verifies what actually ran and returns ObservedBuild. The owner
selects an opaque run, never an executable path or caller-authored observation.
Registry metadata does not admit proof or assert any outcomes.
"""
from dataclasses import asdict
from contextlib import contextmanager
import json

if __package__:
    from .approved_build_target import ObservedBuild, _ID, _valid, bind
else:
    from approved_build_target import ObservedBuild, _ID, _valid, bind


class ObservedBuildRegistry:
    def __init__(self,db,*,active,reviewed,runner):
        if not all(callable(value) for value in (active,reviewed,runner)):
            raise ValueError("Trusted active, review and runner resolvers are required.")
        self.db,self.active,self.reviewed,self.runner=db,active,reviewed,runner
        with self._transaction():
            db.execute("""CREATE TABLE IF NOT EXISTS selected_build_runs_v1 (
                 product TEXT NOT NULL, case_id TEXT NOT NULL, check_receipt TEXT NOT NULL,
                 run TEXT NOT NULL, scope TEXT NOT NULL, build TEXT NOT NULL,
                 PRIMARY KEY(product,case_id,check_receipt,run)) WITHOUT ROWID""")

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _resolve(self,selection):
        if type(selection) is not tuple or len(selection)!=5 or not all(_valid(_ID,item) for item in selection):
            raise ValueError("Select exact product, case, decision, check and run.")
        product,case_id,baseline,check,run=selection
        approval=self.active(product,case_id)
        checks=self.reviewed(product,case_id,baseline,check)
        measured=self.runner(run)
        if (not isinstance(measured,ObservedBuild) or measured.run!=run or not isinstance(approval,dict)
                or approval.get("receipt")!=baseline or checks is None or checks.check_receipt!=check):
            raise ValueError("The claimed build is not the selected current approved run.")
        target,_=bind(approval,checks,measured)
        if (target.product,target.case)!=(product,case_id):
            raise ValueError("The exact run falls outside the product case.")
        return (*selection[:2],check,run),target.decision_hash,measured,(approval,checks,measured)

    def register_from_owner(self,selection,*,choice):
        if choice!="register_measured_run":
            raise ValueError("An explicit owner selection is required.")
        with self._transaction():
            key,basis,build,_=self._resolve(selection)
            payload=json.dumps(asdict(build),sort_keys=True,separators=(",",":"))
            found=self.db.execute("SELECT scope,build FROM selected_build_runs_v1 WHERE product=? AND case_id=? AND check_receipt=? AND run=?",key).fetchone()
            if found is not None:
                if found!=(basis,payload):
                    raise ValueError("An existing run cannot be replaced.")
                return "recorded"
            self.db.execute("INSERT INTO selected_build_runs_v1 VALUES (?,?,?,?,?,?)",(*key,basis,payload))
            return "recorded"

    def read_live(self,selection):
        try:
            key,basis,build,signals=self._resolve(selection)
            payload=json.dumps(asdict(build),sort_keys=True,separators=(",",":"))
            found=self.db.execute("SELECT scope,build FROM selected_build_runs_v1 WHERE product=? AND case_id=? AND check_receipt=? AND run=?",key).fetchone()
            return signals if found==(basis,payload) else None
        except (ValueError,TypeError,KeyError):
            return None
