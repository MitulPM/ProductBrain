from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sqlite3
import unittest
from unittest.mock import patch

from engine.python.evidence_store import EvidenceStore
from engine.python.selected_files import Entry, _open_at, _parts, _stamp, owner_selected, preview, read_approved
from engine.python.selected_file_watch import SelectedFileWatch, WatchGrant, WatchTarget, WatchUnavailable, selection_digest, stage_local_evidence


def digest(raw):
    return sha256(raw).hexdigest()


class Clock:
    now=1

    def __call__(self):
        return self.now


@contextmanager
def watch_fixture(count=2,*,notifications=False,coalesce=.25):
    with TemporaryDirectory() as work, closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        home=Path(work)
        folder=home/"selected"
        folder.mkdir()
        (folder/"notes").mkdir()
        for i in range(count):
            (folder/"notes"/f"doc-{i}.md").write_text(f"# Record {i}\nOriginal protected paragraph.\n",encoding="utf-8")
        (folder/"unselected.md").write_text("Unselected private note.",encoding="utf-8")
        store=EvidenceStore(db)
        product="a"*32
        with owner_selected(folder) as (fd,root_key):
            rows,_=preview(fd)
            targets=[]
            for i in range(count):
                row=next(item for item in rows if item.path==f"notes/doc-{i}.md")
                raw,_,_=read_approved(fd,row)
                reference=store.ingest(product,f"Fixture record {i}.md",raw)
                targets.append(WatchTarget("source-"+str(i),row,reference,digest(raw),("case-"+str(i),)))
        targets=tuple(targets)
        grant=WatchGrant("local-workspace",product,"watch-grant",1,selection_digest(targets),root_key,100)
        current=[grant]
        clock=Clock()
        staged=[]
        def stage(observation,raw,still_allowed):
            result=stage_local_evidence(store,observation,raw,still_allowed)
            if result: staged.append((observation,result))
            return result
        watch=SelectedFileWatch(folder,targets,grant,lambda:current[0],stage,clock=clock,notifications=notifications,coalesce=coalesce)
        with watch:
            yield home,folder,watch,current,clock,store,targets,staged


class FileWatchTest(unittest.TestCase):
    def test_borrow_exact_foreground_metadata_authority_without_content(self):
        from engine.python import local_metadata_boundary as boundary
        with watch_fixture(1,notifications=True) as (_,folder,watch,current,clock,store,targets,staged):
            with (patch.object(boundary,"RetainedLocalMetadataRoot") as capture,
                  patch.object(watch,"_read",side_effect=AssertionError("content read")),
                  patch("engine.python.selected_file_watch.os.scandir",side_effect=AssertionError("enumerated"))):
                borrowed=watch.borrow_metadata_root()
                self.assertIs(borrowed._root,capture.return_value)
                args=capture.call_args.args
                self.assertEqual(args[1],str(folder))
                self.assertEqual(args[2],watch._parents[targets[0].source_id])
                self.assertIs(args[3],targets[0]);self.assertIs(args[4],current[0])
                self.assertIs(args[5](),current[0]);self.assertEqual(args[6](),clock.now)
                # Worker projection does not invoke the owner resolver.
                with patch.object(watch,"_resolve",side_effect=AssertionError("worker touched owner resolver")):
                    self.assertIs(args[5](),current[0])
                with self.assertRaises(WatchUnavailable):watch.borrow_metadata_root()
                self.assertEqual(watch.fetch_attempts,0);self.assertFalse(staged)
                watch.disable()
                self.assertIsNone(args[5]())
                with self.assertRaises(WatchUnavailable):watch.borrow_metadata_root()
                capture.assert_called_once()

    def test_borrow_requires_active_single_notified_untouched_scope(self):
        from engine.python import local_metadata_boundary as boundary
        for count,notified in ((2,False),(1,False)):
            with watch_fixture(count,notifications=notified) as (_,folder,watch,current,clock,store,targets,staged):
                with patch.object(boundary,"RetainedLocalMetadataRoot") as capture:
                    with self.assertRaises(WatchUnavailable):watch.borrow_metadata_root()
                    capture.assert_not_called()
        with watch_fixture(1,notifications=True) as (_,folder,watch,current,clock,store,targets,staged):
            with patch.object(boundary,"RetainedLocalMetadataRoot") as capture:
                watch.notify(targets[0].source_id)
                with self.assertRaises(WatchUnavailable):watch.borrow_metadata_root()
                capture.assert_not_called()
            current[0]=replace(current[0],generation=current[0].generation+1)
            with patch.object(boundary,"RetainedLocalMetadataRoot") as capture:
                with self.assertRaises(WatchUnavailable):watch.borrow_metadata_root()
                capture.assert_not_called()

    def test_metadata_status_reports_only_actual_check_and_current_eligible_grant(self):
        from datetime import datetime
        with watch_fixture(1,notifications=True) as (_,folder,watch,current,clock,store,targets,staged):
            self.assertEqual(watch.metadata_status(),{"last_checked_utc":None,"next_eligible_ms":2000})
            leaf=folder/"notes"/"doc-0.md"
            watch._notice.close();watch._notice=None
            leaf.write_bytes(b"Real selected edit")
            with patch.object(watch,"_read",side_effect=AssertionError("Metadata read contents")),                  patch("engine.python.selected_file_watch.os.scandir",side_effect=AssertionError("Enumerated")):
                clock.now+=2
                # Read-only status must not perform a now-due stat.
                with patch.object(watch,"_metadata_stamp",side_effect=AssertionError("Status performed stat")):
                    self.assertEqual(watch.metadata_status(),{"last_checked_utc":None,"next_eligible_ms":0})
                self.assertTrue(watch.poll_notifications())
                observed=watch.metadata_status()
                self.assertIsNotNone(datetime.fromisoformat(observed["last_checked_utc"]).tzinfo)
                self.assertEqual(observed["next_eligible_ms"],2000)
                self.assertEqual(watch.fetch_attempts,0);self.assertFalse(staged)
                clock.now+=1
                self.assertEqual(watch.metadata_status(),{**observed,"next_eligible_ms":1000})
                current[0]=replace(current[0],generation=current[0].generation+1)
                self.assertIsNone(watch.metadata_status())
                self.assertFalse(watch.poll_notifications())
                self.assertIsNone(watch.metadata_status())
            self.assertEqual(store.passage(current[0].product,targets[0].original_ref)["raw"],b"# Record 0\nOriginal protected paragraph.\n")
        with watch_fixture(1,notifications=True) as (_,folder,watch,current,clock,store,targets,staged):
            clock.now=99
            self.assertFalse(watch.poll_notifications())
            self.assertIsNone(watch.metadata_status()["next_eligible_ms"])
            clock.now=100
            self.assertIsNone(watch.metadata_status())
            self.assertEqual(watch.fetch_attempts,0);self.assertFalse(staged)
        with watch_fixture(1,notifications=False) as (_,folder,watch,current,clock,store,targets,staged):
            self.assertIsNone(watch.metadata_status())

    def test_missed_leaf_notification_reconciles_metadata_once_without_read(self):
        with watch_fixture(1,notifications=True) as (_,folder,watch,current,clock,store,targets,staged):
            leaf=folder/"notes"/"doc-0.md"
            # Real selected file changes after losing all notifications.
            watch._notice.close()
            watch._notice=None
            watch._needs_rearm=True
            prior_inode=leaf.stat().st_ino
            temporary=leaf.with_name("new.md")
            temporary.write_bytes(b"One revised paragraph.")
            os.replace(temporary,leaf)
            self.assertNotEqual(leaf.stat().st_ino,prior_inode)
            with patch.object(watch,"_read",side_effect=AssertionError("content read without Run")), \
                 patch("engine.python.selected_file_watch.os.scandir",side_effect=AssertionError("enumerated")):
                self.assertFalse(watch.poll_notifications())
                clock.now+=2
                self.assertTrue(watch.poll_notifications())
                self.assertEqual(watch.fetch_attempts,0)
                self.assertGreater(watch.pending_delay(),0)
                clock.now+=1
                self.assertTrue(watch.poll_notifications())
                self.assertEqual(watch.pending_delay(),0)
                clock.now+=2
                self.assertTrue(watch.poll_notifications())
                self.assertEqual(watch.pending_delay(),0)
                self.assertFalse(staged)
            result=watch.tick(reconcile=True,limit=1)
            self.assertEqual((result.state,len(result.changes),watch.fetch_attempts),("checked",1,1))
            self.assertEqual(result.changes[0].observation.cases,("case-0",))
            self.assertEqual(store.passage(current[0].product,targets[0].original_ref)["raw"],b"# Record 0\nOriginal protected paragraph.\n")
            clock.now+=2
            self.assertFalse(watch.poll_notifications())
            self.assertEqual(len(staged),1)

    def test_distinct_atomic_missed_edit_reopens_an_already_settled_queue(self):
        from engine.python.discovery_api import LOCAL_NOTIFICATION_SETTLE_SECONDS
        with watch_fixture(1,notifications=True,coalesce=LOCAL_NOTIFICATION_SETTLE_SECONDS) as (_,folder,watch,current,clock,store,targets,staged):
            source=folder/"notes"/"doc-0.md"
            # Allocate both replacement files while the original is alive;
            # each inode is distinct without holding open an unlinked inode
            # (which would delay the real notification retirement).
            intermediate=source.with_name("intermediate.md")
            intermediate.write_bytes(b"Intermediate revision.")
            final=source.with_name("final.md")
            final.write_bytes(b"Final independently reviewed revision.")
            identities={path.stat().st_ino for path in (source,intermediate,final)}
            self.assertEqual(len(identities),3)
            final_identity=final.stat().st_ino
            os.replace(intermediate,source)
            self.assertTrue(watch.poll_notifications())
            self.assertIsNone(watch._notice)
            self.assertTrue(watch._needs_rearm)
            clock.now+=LOCAL_NOTIFICATION_SETTLE_SECONDS
            self.assertTrue(watch.poll_notifications())
            self.assertEqual(watch.pending_delay(),0)
            os.replace(final,source)
            self.assertEqual(source.stat().st_ino,final_identity)
            with patch.object(watch,"_read",side_effect=AssertionError("content read before Run")), \
                 patch("engine.python.selected_file_watch.os.scandir",side_effect=AssertionError("enumerated")):
                clock.now+=2
                self.assertTrue(watch.poll_notifications())
                self.assertAlmostEqual(watch.pending_delay(),LOCAL_NOTIFICATION_SETTLE_SECONDS)
                # Delayed observation missed the former 250ms state.
                clock.now+=.6
                self.assertTrue(watch.poll_notifications())
                self.assertGreater(watch.pending_delay(),0)
                clock.now+=LOCAL_NOTIFICATION_SETTLE_SECONDS
                self.assertTrue(watch.poll_notifications())
                self.assertEqual(watch.pending_delay(),0)
                clock.now+=2
                self.assertTrue(watch.poll_notifications())
                self.assertEqual(watch.pending_delay(),0)
                self.assertFalse(staged)
                self.assertEqual(watch.fetch_attempts,0)
            result=watch.tick(reconcile=True,limit=1)
            self.assertEqual((result.state,len(result.changes),watch.fetch_attempts),("checked",1,1))
            self.assertEqual(len(staged),1)
            latest=store.passage(current[0].product,result.changes[0].evidence_ref)
            self.assertEqual(latest["raw"],b"Final independently reviewed revision.")
            self.assertEqual(store.passage(current[0].product,targets[0].original_ref)["raw"],
                b"# Record 0\nOriginal protected paragraph.\n")

    def test_same_stamp_hint_queues_once_and_explicit_read_dedupes(self):
        with watch_fixture(1,notifications=True) as (_,folder,watch,_,clock,_,targets,staged):
            source=folder/"notes"/"doc-0.md"
            source.write_bytes(source.read_bytes())  # real inotify MODIFY/CLOSE_WRITE, same bytes
            # Model a metadata observation already seeing the current stamp
            # before receipt of its genuine leaf hint (also coarse FS clocks).
            target=targets[0]
            watch._observed_stamp[target.source_id]=watch._metadata_stamp(target)
            with patch.object(watch,"_read",side_effect=AssertionError("content read without explicit Run")):
                self.assertTrue(watch.poll_notifications())
                deadline=watch._queue[target.source_id]
                # A duplicate event with identical stamp is only a suggestion,
                # never a new debounce deadline.
                with patch.object(watch._notice,"drain",return_value=(True,False)):
                    clock.now+=1
                    self.assertTrue(watch.poll_notifications())
                    self.assertEqual(watch._queue[target.source_id],deadline)
                    self.assertEqual(watch.pending_delay(),0)
                self.assertEqual(watch.fetch_attempts,0)
                self.assertFalse(staged)
            result=watch.tick(reconcile=True,limit=1)
            self.assertEqual((result.state,result.checked,result.changes,watch.fetch_attempts),("checked",1,(),1))
            self.assertFalse(staged)

    def test_metadata_reconciliation_revokes_on_replaced_parent_and_symlink(self):
        for attack in ("parent","symlink","hardlink","root","revoked"):
            with self.subTest(attack=attack),watch_fixture(1,notifications=True) as (home,folder,watch,current,clock,_,_,staged):
                watch._notice.close();watch._notice=None
                leaf=folder/"notes"/"doc-0.md"
                if attack=="parent":
                    leaf.parent.rename(folder/"moved");leaf.parent.mkdir();leaf.write_bytes(b"Different parent")
                elif attack=="root":
                    folder.rename(home/"moved");folder.mkdir();(folder/"notes").mkdir();leaf.write_bytes(b"Different root")
                elif attack=="symlink":
                    other=home/"outside.md";other.write_bytes(b"Do not read");leaf.unlink();leaf.symlink_to(other)
                elif attack=="hardlink":
                    other=home/"outside.md";other.write_bytes(b"Do not read");leaf.unlink();os.link(other,leaf)
                else: current[0]=replace(current[0],generation=2)
                clock.now+=2
                with patch.object(watch,"_read",side_effect=AssertionError("content read")):
                    self.assertFalse(watch.poll_notifications())
                self.assertFalse(watch.active())
                self.assertEqual(watch.fetch_attempts,0)
                self.assertFalse(staged)
                self.assertEqual(watch.tick(reconcile=True).state,"disabled")

    def test_coalesced_single_case_and_original_exact_passage(self):
        with watch_fixture() as (_,folder,watch,grant,clock,store,targets,staged):
            path=folder/"notes"/"doc-0.md"
            old=store.passage(grant[0].product,targets[0].original_ref,None,None)["raw"]
            path.write_text("# Record 0\nChanged one paragraph.\n",encoding="utf-8")
            self.assertTrue(watch.notify("source-0"))
            self.assertTrue(watch.notify("source-0"))
            self.assertFalse(watch.notify("unselected.md"))
            self.assertEqual(watch.tick().state,"waiting")
            clock.now+=1
            result=watch.tick()
            self.assertEqual((result.checked,len(result.changes),len(staged)),(1,1,1))
            self.assertEqual(result.changes[0].observation.cases,("case-0",))
            self.assertIn(b"Changed one paragraph",store.passage(grant[0].product,result.changes[0].evidence_ref,None,None)["raw"])
            self.assertEqual(store.passage(grant[0].product,targets[0].original_ref,None,None)["raw"],old)
            self.assertFalse(watch.tick(reconcile=True).changes)
            self.assertEqual(len(staged),1)
            self.assertNotIn(str(folder),repr(result))

    def test_atomic_save_same_leaf_and_wake_reconciliation_exclude_sibling(self):
        with watch_fixture(6) as (_,folder,watch,_,clock,_,_,staged):
            source=folder/"notes"/"doc-5.md"
            temporary=folder/"notes"/"scratch.md"
            temporary.write_text("Atomic changed contents.",encoding="utf-8")
            before=source.stat().st_ino
            os.replace(temporary,source)
            self.assertNotEqual(before,source.stat().st_ino)
            (folder/"unselected.md").write_text("Do not read this.",encoding="utf-8")
            self.assertEqual(watch.tick().state,"waiting")
            clock.now+=20
            with patch("engine.python.selected_file_watch.os.scandir",side_effect=AssertionError("watcher enumerated a directory")):
                first=watch.tick(reconcile=True,limit=4)
                second=watch.tick(reconcile=True,limit=4)
            self.assertEqual(first.checked,4)
            self.assertFalse(first.changes)
            self.assertEqual([change.observation.source_id for change in second.changes],["source-5"])
            self.assertEqual(len(staged),1)

    def test_rename_delete_symlink_and_invalid_bytes_leave_original_intact(self):
        with watch_fixture() as (home,folder,watch,grant,_,store,targets,staged):
            path=folder/"notes"/"doc-0.md"
            path.rename(path.with_name("renamed.md"))
            first=watch.tick(reconcile=True)
            self.assertEqual((first.state,first.unavailable),("partial",1))
            outside=home/"secret.md"
            outside.write_text("Secret outside selected scope.",encoding="utf-8")
            path.symlink_to(outside)
            self.assertEqual(watch.tick(reconcile=True).unavailable,1)
            path.unlink()
            path.write_bytes(b"NUL\0\xff")
            self.assertEqual(watch.tick(reconcile=True).unavailable,1)
            self.assertFalse(staged)
            self.assertIn(b"Original protected paragraph",store.passage(grant[0].product,targets[0].original_ref,None,None)["raw"])

    def test_replaced_directory_or_root_fails_closed(self):
        with watch_fixture() as (_,folder,watch,_,_,_,_,staged):
            notes=folder/"notes"
            notes.rename(notes.with_name("moved"))
            notes.mkdir()
            (notes/"doc-0.md").write_text("Replacement directory.",encoding="utf-8")
            denied=watch.tick(reconcile=True)
            self.assertEqual((denied.state,denied.unavailable),("partial",2))
            folder.rename(folder.with_name("moved-selected"))
            folder.mkdir()
            self.assertEqual(watch.tick(reconcile=True).state,"unavailable")
            self.assertEqual(watch.tick(reconcile=True).state,"disabled")
            self.assertFalse(staged)

    def test_revoke_or_expire_after_read_never_stages_new_bytes(self):
        for condition in ("revoked","expired"):
            with self.subTest(condition=condition),watch_fixture() as (_,folder,watch,current,clock,_,_,staged):
                (folder/"notes"/"doc-0.md").write_text("Late file content.",encoding="utf-8")
                original=watch._read
                def interrupted(fd,target):
                    raw=original(fd,target)
                    if condition=="revoked": current[0]=replace(current[0],generation=2)
                    else: clock.now=105
                    return raw
                with patch.object(watch,"_read",side_effect=interrupted):
                    self.assertEqual(watch.tick(reconcile=True).state,"disabled")
                self.assertFalse(staged)
                self.assertFalse(watch.notify("source-0"))

    def test_disable_retains_manual_owner_selected_reader_and_retry_dedupes(self):
        with watch_fixture() as (_,folder,watch,_,_,_,_,staged):
            path=folder/"notes"/"doc-0.md"
            path.write_text("Revised bytes.",encoding="utf-8")
            self.assertEqual(len(watch.tick(reconcile=True).changes),1)
            self.assertFalse(watch.tick(reconcile=True).changes)
            watch.disable()
            self.assertEqual(watch.tick(reconcile=True).state,"disabled")
            with owner_selected(folder) as (fd,_):
                with _open_at(fd,_parts("notes"),os.O_RDONLY|os.O_DIRECTORY) as parent:
                    info=os.stat("doc-0.md",dir_fd=parent,follow_symlinks=False)
                    selected=Entry("doc-0.md",info.st_size,_stamp(info),"selected")
                    self.assertEqual(read_approved(parent,selected)[0],b"Revised bytes.")
            self.assertEqual(len(staged),1)

    def test_reconciliation_does_not_starve_and_reversion_does_not_duplicate_revision(self):
        with watch_fixture() as (_,folder,watch,_,clock,_,targets,staged):
            noisy=folder/"notes"/"doc-0.md"
            missing=folder/"notes"/"doc-1.md"
            old=missing.read_bytes()
            changed=b"Changed without a notification."
            missing.write_bytes(changed)
            for _ in range(2):
                self.assertTrue(watch.notify("source-0"))
                clock.now+=1
                watch.tick(reconcile=True,limit=1)
            self.assertEqual([item[0].source_id for item in staged],["source-1"])
            revised=staged[-1][1]
            missing.write_bytes(old)
            watch.tick(reconcile=True)
            self.assertEqual(staged[-1][1],targets[1].original_ref)
            missing.write_bytes(changed)
            watch.tick(reconcile=True)
            self.assertEqual(staged[-1][1],revised)
            self.assertEqual(len(set(item[0].receipt for item in staged)),3)
            self.assertTrue(noisy.exists())

    def test_one_failed_staging_page_is_partial_and_retries_without_losing_baseline(self):
        with watch_fixture() as (_,folder,watch,current,_,store,targets,staged):
            path=folder/"notes"/"doc-0.md"
            path.write_text("A later paragraph.",encoding="utf-8")
            with patch.object(watch,"_stage",side_effect=OSError("Underlying private path")):
                first=watch.tick(reconcile=True,limit=1)
            self.assertEqual((first.state,first.unavailable,first.changes),("partial",1,()))
            self.assertNotIn("Underlying private path",repr(first))
            inspected=watch.tick(reconcile=True,limit=2)
            self.assertEqual(len(inspected.changes),1)
            self.assertEqual(len(staged),1)
            self.assertIn(b"Original protected paragraph",store.passage(current[0].product,targets[0].original_ref,None,None)["raw"])

    def test_stale_or_unbound_selection_cannot_start(self):
        with watch_fixture() as (_,folder,_,current,clock,_,targets,_):
            with self.assertRaises(WatchUnavailable):
                SelectedFileWatch(folder,targets,replace(current[0],authority="other"),lambda:current[0],lambda *_: self.fail(),clock=clock)
            with self.assertRaises(WatchUnavailable):
                SelectedFileWatch(folder,tuple(reversed(targets)),current[0],lambda:current[0],lambda *_: self.fail(),clock=clock)
