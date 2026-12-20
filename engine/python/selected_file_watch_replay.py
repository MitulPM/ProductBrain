"""Sealed PRB-067 proof over synthetic files and a disposable in-memory evidence store."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import active_count

if __package__:
    from . import selected_file_watch as watch_module
    from .evidence_store import EvidenceStore
    from .selected_files import Entry, _stamp, owner_selected, read_approved
else:
    import selected_file_watch as watch_module
    from evidence_store import EvidenceStore
    from selected_files import Entry, _stamp, owner_selected, read_approved

PRODUCT = "a" * 32
SOURCE = "chosen-local-note"
OLD = b"# Selected source\r\nExisting paid editors retain access.\r\n"
FIRST = b"# Selected source\r\nGuest comments do not add a seat.\r\n"
MISSED = b"# Selected source\r\nGuest comments do not add a paid seat.\r\n"


def replay():
    with TemporaryDirectory(prefix="productbrain-watch-fixture-") as stage, closing(
            sqlite3.connect(":memory:", isolation_level=None)) as db:
        private=Path(stage)
        folder=private/"chosen"
        folder.mkdir()
        path=folder/"notes.md"
        path.write_bytes(OLD)
        unrelated=folder/"unselected.md"
        unrelated.write_bytes(b"Unselected draft.")
        outside=private/"never-read.md"
        outside.write_bytes(b"Outside the selection.")
        store=EvidenceStore(db)
        with owner_selected(folder) as (root,root_fingerprint):
            # A native chooser already accepted this exact leaf. Even initial
            # fixture setup captures just that file, never an inventory.
            info=os.stat(path.name,dir_fd=root,follow_symlinks=False)
            selected=Entry(path.name,info.st_size,_stamp(info),"selected")
            raw,_,_=read_approved(root,selected)
            if raw!=OLD:
                raise ValueError("The selected fixture baseline changed.")
            baseline=store.ingest(PRODUCT,"Chosen document.md",raw)
        targets=(watch_module.WatchTarget(SOURCE,selected,baseline,sha256(OLD).hexdigest(),("only-affected-case",)),)
        grant=watch_module.WatchGrant("fixture-workspace",PRODUCT,"fixture-authority",1,
                                      watch_module.selection_digest(targets),root_fingerprint,100)
        active=[grant]
        clock=[1.0]
        staged=[]
        enumeration=[]
        open_attempts=[]
        original_scan,original_list,original_open=os.scandir,os.listdir,os.open
        def reject_enumeration(*_args,**_kwargs):
            enumeration.append(True)
            raise OSError("Only already selected files may be read.")
        def narrow_open(name,*args,**kwargs):
            if isinstance(name,(str,bytes,os.PathLike)) and Path(os.fsdecode(name)).name in {unrelated.name,outside.name}:
                open_attempts.append(True)
                raise OSError("Outside the selected fixture source.")
            return original_open(name,*args,**kwargs)
        def record(observation,data,current):
            result=watch_module.stage_local_evidence(store,observation,data,current)
            if result:
                staged.append(observation)
            return result
        threads=active_count()
        os.scandir,os.listdir,os.open=reject_enumeration,reject_enumeration,narrow_open
        try:
            with watch_module.SelectedFileWatch(folder,targets,grant,lambda:active[0],record,clock=lambda:clock[0]) as watch:
                replacement=folder/"atomic.tmp"
                replacement.write_bytes(FIRST)
                os.replace(replacement,path)
                unrelated.write_bytes(b"Unselected edit.")
                hinted=watch.notify(SOURCE) and watch.notify(SOURCE) and not watch.notify(unrelated.name)
                early=watch.tick()
                clock[0]+=1
                changed=watch.tick()
                exact_first=(len(changed.changes)==1 and store.passage(PRODUCT,changed.changes[0].evidence_ref,None,None)["raw"]==FIRST)
                old_exact=store.passage(PRODUCT,baseline,None,None)["raw"]==OLD
                # Simulate an editor changing the selected file immediately
                # after the stable descriptor read, before path validation.
                path.write_bytes(b"Transient paragraph during editor save.")
                real_read=watch_module.read_approved
                def racing_read(parent,entry):
                    result=real_read(parent,entry)
                    path.write_bytes(MISSED)
                    return result
                watch.notify(SOURCE)
                clock[0]+=1
                watch_module.read_approved=racing_read
                try:
                    unstable=watch.tick()
                finally:
                    watch_module.read_approved=real_read
                without_hint=watch.tick()
                repaired=watch.tick(reconcile=True,limit=1)
                exact_latest=(len(repaired.changes)==1 and store.passage(PRODUCT,repaired.changes[0].evidence_ref,None,None)["raw"]==MISSED)
                no_duplicate=not watch.tick(reconcile=True).changes
                path.unlink()
                path.symlink_to(outside)
                denied=watch.tick(reconcile=True)
                path.unlink()
                path.write_bytes(b"Post-revocation content must not be staged.")
                watch.notify(SOURCE)
                clock[0]+=1
                active[0]=replace(grant,generation=2)
                revoked=watch.tick(reconcile=True)
                scoped=all(row.cases==("only-affected-case",) and row.source_id==SOURCE for row in staged)
                return {
                    "state":"selected_file_watch_replay","fixture_only":True,
                    "coalesced":hinted and early.state=="waiting" and changed.checked==1 and exact_first,
                    "unstable_denied":unstable.state=="partial" and unstable.unavailable==1 and not unstable.changes,
                    "exact_history":old_exact and exact_latest and store.passage(PRODUCT,baseline,None,None)["raw"]==OLD,
                    "missed_reconciled":without_hint.state=="waiting" and repaired.checked==1 and exact_latest and no_duplicate,
                    "symlink_denied":denied.state=="partial" and denied.unavailable==1 and not denied.changes,
                    "revoked_no_effect":revoked.state=="disabled" and not revoked.changes and len(staged)==2,
                    "unrelated_unread":not enumeration and not open_attempts and scoped,
                    "no_daemon":active_count()==threads and watch.tick().state=="disabled",
                }
        finally:
            os.scandir,os.listdir,os.open=original_scan,original_list,original_open
