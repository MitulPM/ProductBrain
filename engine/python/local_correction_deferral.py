"""Ordinary serialized desktop-owner access to one exact linked correction."""
from contextlib import closing
import os
import sqlite3
import stat

if __package__:
    from .correction_attention_journal import CorrectionAttentionJournal
    from .draft_api import action as draft_action
    from .draft_store import _readonly
    from .evidence_api import _private_file
else:
    from correction_attention_journal import CorrectionAttentionJournal
    from draft_api import action as draft_action
    from draft_store import _readonly
    from evidence_api import _private_file

_FILE = "correction-attention-v1.sqlite3"
_UNKNOWN = {"state":"review_needed","coverage":"not_checked","correction":"unknown"}


def _request(owner):
    path = _private_file(owner.root,"drafts-v1.sqlite3")
    with closing(_readonly(path)) as db:
        if db.execute("PRAGMA user_version").fetchone() != (1,):
            return None
        identity = db.execute("SELECT product,draft FROM draft_workspace WHERE slot=1").fetchone()
    if not identity:
        return None
    current = draft_action(owner.root,"read_draft",{"product":identity[0],"draft":identity[1],"mode":"latest_saved"})
    if current.get("state") != "draft":
        return None
    record=current["record"]
    return {**{k:record[k] for k in ("product","draft","revision","receipt")},
            "case_id":record["body"]["active_case"]}


def _trusted(path):
    info = path.lstat()
    if not (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600):
        raise OSError("Untrusted correction deferral store")


def _connection(path, *, read_only):
    _trusted(path)
    if read_only:
        return _readonly(path)
    db=sqlite3.connect(path.absolute().as_uri()+"?mode=rw",uri=True,timeout=3)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        return db
    except BaseException:
        db.close()
        raise


def action(owner, operation, payload=None):
    # Both operations are callable only inside the existing authenticated
    # desktop dispatcher. No paths, case identities or authority from renderer.
    read = operation == "read_current_correction_deferral"
    if (read and payload is not None) or (not read and operation != "defer_current_correction"):
        return {"state":"unavailable"}
    try:
        request=_request(owner)
        if request is None:
            return dict(_UNKNOWN) if read else {"state":"review_again"}
        path=_private_file(owner.root,_FILE)
        if not path.exists():
            # No file on ordinary read, or on invalid/stale confirmation.
            with closing(sqlite3.connect(":memory:")) as db:
                journal=CorrectionAttentionJournal(db,owner)
                if read:
                    return journal.read(owner,request)
                preview=journal.defer(owner,request,payload)
                if preview.get("state")!="recorded":
                    return preview
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb"):
                pass
            with closing(_connection(path,read_only=False)) as db:
                return CorrectionAttentionJournal(db,owner).defer(owner,request,payload)
        with closing(_connection(path,read_only=read)) as db:
            journal=CorrectionAttentionJournal(db,owner,read_only=True)
            return journal.read(owner,request) if read else journal.defer(owner,request,payload)
    except (AttributeError,KeyError,TypeError,ValueError,OSError,sqlite3.Error):
        return dict(_UNKNOWN) if read else {"state":"unavailable"}
