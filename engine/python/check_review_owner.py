"""Owner-facing typed check review; evidence collection is deliberately separate."""
from contextlib import closing
from datetime import datetime,timezone
from dataclasses import asdict
import os
import sqlite3

if __package__:
    from .approval_owner import ApprovalOwner
    from .evidence_api import _private_file
    from .local_approval_store import _exact,_hex,_require
    from .reviewed_check_store import ReviewedCheckStore
else:
    from approval_owner import ApprovalOwner
    from evidence_api import _private_file
    from local_approval_store import _exact,_hex,_require
    from reviewed_check_store import ReviewedCheckStore

_FILE="reviewed-checks-v1.sqlite3"
_OPERATIONS={"prepare_build_checks","approve_build_checks","read_build_checks","read_current_build_checks"}


class CheckReviewOwner:
    def __init__(self, approval_owner):
        _require(isinstance(approval_owner,ApprovalOwner),"An authenticated local owner is required.")
        self.approval=approval_owner

    def _resolve(self,product,case):
        clock=self.approval.clock or (lambda: datetime.now(timezone.utc))
        now=clock()
        _require(isinstance(now,datetime) and now.tzinfo is not None,"A trusted clock is required.")
        utc=now.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
        return self.approval("read_baseline",{"product":product,"case_id":case,"recorded_at":utc,"effective_at":utc})

    def __call__(self,operation,data):
        if operation not in _OPERATIONS:
            return {"state":"unavailable"}
        try:
            base={"product","case_id","baseline_receipt"}
            explicit={"expected_comment","expected_seats"}
            confirm={"choice","attempt","review_digest"}
            fields=base|({"check_receipt"} if operation=="read_build_checks" else set() if operation=="read_current_build_checks"
                          else explicit|(confirm if operation=="approve_build_checks" else set()))
            _exact(data,fields)
            scope=tuple(_hex(data[k]) for k in ("product","case_id","baseline_receipt"))
            checks={k:data[k] for k in explicit if k in data}
            path=_private_file(self.approval.root,_FILE)
            read_only=operation in ("read_build_checks","read_current_build_checks")
            def store(db):
                return ReviewedCheckStore(db,owner=self.approval.workspace_binding,resolve_current=self._resolve,read_only=read_only)
            if not path.exists():
                if operation in ("read_build_checks","read_current_build_checks"):
                    return {"state":"unavailable"}
                with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
                    preview=store(db).prepare(*scope,**checks)
                if operation=="prepare_build_checks":
                    return preview
                _require(data["choice"]=="approve_checks" and data["review_digest"]==preview["review_digest"],
                         "Review the exact typed checks before approving.")
                _hex(data["attempt"]);_hex(data["review_digest"],64)
                with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):
                    pass
            with closing(self.approval._open(path,read_only=read_only)) as db:
                journal=store(db)
                if operation=="prepare_build_checks":
                    return journal.prepare(*scope,**checks)
                if operation=="approve_build_checks":
                    approval=journal.approve(*scope,**checks,**{key:data[key] for key in confirm})
                elif operation=="read_current_build_checks":
                    approval=journal.read_one(*scope)
                else:
                    approval=journal.read(*scope,data["check_receipt"])
                return {"state":"reviewed_checks",**asdict(approval)} if approval else {"state":"unavailable"}
        except (OSError,ValueError,TypeError,sqlite3.Error):
            return {"state":"unavailable"}
