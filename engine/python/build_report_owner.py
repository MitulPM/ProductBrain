"""Read observer-recorded verification outcomes in the authenticated local app.

The app does not import a caller-authored pass/fail file. Only the trusted
runner path can use BuildVerificationJournal to record an actual evaluation.
This route exposes exact reviewed checks (not new current verification).
"""
from contextlib import closing
import json
import os
import sqlite3
import stat

if __package__:
    from .approved_build_target import _digest,_valid,_ID,_SHA
    from .draft_store import _readonly
    from .evidence_api import _private_file
    from .local_approval_store import _exact,_hex,_require
else:
    from approved_build_target import _digest,_valid,_ID,_SHA
    from draft_store import _readonly
    from evidence_api import _private_file
    from local_approval_store import _exact,_hex,_require

REPORTS="local-build-verification-v1.sqlite3"


def read_build_reports(check_owner,raw):
    unavailable={"state":"unavailable"}
    try:
        _exact(raw,("product","case_id","baseline_receipt","check_receipt"))
        scope=tuple(_hex(raw[k]) for k in ("product","case_id","baseline_receipt","check_receipt"))
        if check_owner("read_build_checks",raw).get("state")!="reviewed_checks":
            return unavailable
        path=_private_file(check_owner.approval.root,REPORTS)
        if not path.exists():
            return {"state":"build_reports","runs":[],"more":False}
        info=path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                 and stat.S_IMODE(info.st_mode)==0o600,"Untrusted report journal.")
        with closing(_readonly(path)) as db:
            rows=db.execute("""SELECT run,receipt,recorded_at,report,digest FROM build_report_v1
                  WHERE product=? AND case_id=? AND baseline=? AND check_receipt=?
                  AND length(CAST(report AS BLOB)) <= 400000 ORDER BY recorded_at DESC, run DESC LIMIT 17""",scope).fetchall()
        runs=[]
        for run,receipt,recorded,raw_result,digest in rows[:16]:
            value=json.loads(raw_result)
            if (_digest(value)!=digest or not _valid(_ID,run) or not _valid(_ID,receipt)
                    or value.get("state")!="build_evaluation" or value.get("run")!=run
                    or value.get("approval_receipt")!=scope[2] or value.get("check_receipt")!=scope[3]
                    or not _valid(_SHA,value.get("artifact_digest"))
                    or type(recorded) is not int or not 0<=recorded<2**53):
                return unavailable
            checks=[]
            for item in value["checks"]:
                if item["id"] not in ("billing","comment") or item["status"] not in ("pass","mismatch","missing","conflicting","stale"):
                    return unavailable
                checks.append({k:item[k] for k in ("id","expected","unit","status","reason")}
                    | {"observations":[{"value":row["value"],"observed_at":row["observed_at"],
                                       "source":row["source"]["reference"]} for row in item["evidence"][:6]],"more_observations":len(item["evidence"])>6})
            if len(checks)!=2 or {item["id"] for item in checks}!={"billing","comment"}:
                return unavailable
            runs.append({"run":run,"receipt":receipt,"recorded_at":recorded,"artifact_digest":value["artifact_digest"],
                "environment":value["environment"],"checks":checks,"all_pass":all(item["status"]=="pass" for item in checks)})
        return {"state":"build_reports","runs":runs,"more":len(rows)>16}
    except (ValueError,TypeError,KeyError,AttributeError,sqlite3.Error,OSError):
        return unavailable
