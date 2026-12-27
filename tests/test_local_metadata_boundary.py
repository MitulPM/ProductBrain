import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.python import local_metadata_boundary as boundary
from engine.python.selected_files import _stamp


def identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


class MetadataTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.leaf = self.root / "selected.txt"
        self.leaf.write_text("synthetic")
        self.ids = identity(self.root)

    def test_reject_unsupported_before_selected_open(self):
        with patch.object(boundary, "_filesystem", return_value=0x794c7630), patch.object(boundary, "_open_beneath") as opened:
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary.exact_metadata(str(self.root), self.leaf.name, self.ids, self.ids)
            opened.assert_not_called()

    def test_fstatfs_failure_and_no_fallback(self):
        with patch.object(boundary, "_filesystem", side_effect=boundary.MetadataUnavailable), patch.object(boundary, "_open_beneath") as opened:
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary.exact_metadata(str(self.root), self.leaf.name, self.ids, self.ids)
            opened.assert_not_called()

    def test_positive_if_root_same_supported_mount(self):
        fd = os.open("/", os.O_PATH|os.O_DIRECTORY)
        try:
            if boundary._filesystem(fd) not in boundary.LOCAL_FS_TYPES or os.fstat(fd).st_dev != self.ids[0]:
                self.skipTest("Disposable folder is not on an approved root filesystem.")
            try:
                with boundary._open_beneath(fd, str(self.root)[1:], directory=True):
                    pass
            except boundary.MetadataUnavailable:
                self.skipTest("openat2 containment is unsupported/refused or folder is another mount.")
        finally:
            os.close(fd)
        self.assertEqual(boundary.exact_metadata(str(self.root), self.leaf.name, self.ids, self.ids), _stamp(self.leaf.stat()))
        self.leaf.unlink()
        self.leaf.symlink_to("/dev/null")
        with self.assertRaises(boundary.MetadataUnavailable):
            boundary.exact_metadata(str(self.root), self.leaf.name, self.ids, self.ids)

    def test_real_openat2_symlink_and_mount_refusal(self):
        fd = os.open(self.root, os.O_PATH|os.O_DIRECTORY)
        try:
            try:
                with boundary._open_beneath(fd, self.leaf.name) as leaf_fd:
                    self.assertEqual(_stamp(os.fstat(leaf_fd)), _stamp(self.leaf.stat()))
                    with self.assertRaises(OSError):
                        os.read(leaf_fd, 1)
            except boundary.MetadataUnavailable:
                self.skipTest("openat2 unsupported/refused in local runtime.")
            (self.root / "link").symlink_to(self.leaf.name)
            with self.assertRaises(boundary.MetadataUnavailable):
                with boundary._open_beneath(fd, "link"):
                    pass
        finally:
            os.close(fd)
        if Path("/proc").stat().st_dev == Path("/").stat().st_dev:
            self.skipTest("No separate mounted /proc available.")
        fd = os.open("/", os.O_PATH|os.O_DIRECTORY)
        try:
            with self.assertRaises(boundary.MetadataUnavailable):
                with boundary._open_beneath(fd, "proc", directory=True):
                    pass
        finally:
            os.close(fd)

    def test_invalid_paths_and_kernel_refusal(self):
        with patch.object(boundary, "_libc", side_effect=boundary.MetadataUnavailable):
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary.exact_metadata(str(self.root), self.leaf.name, self.ids, self.ids)
        for name in ("../selected.txt", "/selected.txt", "a/../selected.txt"):
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary.exact_metadata(str(self.root), name, self.ids, self.ids)


class RetainedRootTest(unittest.TestCase):
    def setUp(self):
        from hashlib import sha256
        from engine.python.selected_files import Entry, owner_selected
        from engine.python.selected_file_watch import WatchGrant,WatchTarget,selection_digest
        # Stock hosted Linux /tmp may be disk-backed. Use an already
        # available writable actual tmpfs, never create or alter a mount.
        self.temp=None
        fd=None
        try:
            fd=os.open("/dev/shm",os.O_PATH|os.O_DIRECTORY|os.O_CLOEXEC|os.O_NOFOLLOW)
            if boundary._filesystem(fd)==boundary._TMPFS:
                # Some sandboxes expose a hidden mount behind a stacked
                # /dev; the conservative retained-root mount proof must
                # also accept the candidate before using it for positives.
                boundary._current_mount("/dev/shm",boundary._mount_id(fd),os.fstat(fd).st_dev,fd)
                self.temp=tempfile.TemporaryDirectory(dir="/dev/shm")
        except (OSError,boundary.MetadataUnavailable):
            pass
        finally:
            if fd is not None:os.close(fd)
        if self.temp is None:
            self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.leaf=self.root/"exact.txt";self.leaf.write_text("synthetic")
        self.stack=owner_selected(str(self.root))
        self.fd,key=self.stack.__enter__()
        self.addCleanup(self.stack.__exit__,None,None,None)
        raw=self.leaf.read_bytes()
        target=WatchTarget("source",Entry(self.leaf.name,len(raw),_stamp(self.leaf.stat()),"selected"),
                           "kept#text",sha256(raw).hexdigest(),())
        self.grant=WatchGrant("workspace","product","authority",1,selection_digest((target,)),key,500)
        self.current=self.grant
        self.now=0
        self.target=target

    def capture(self):
        item=boundary.RetainedLocalMetadataRoot(self.fd,str(self.root),identity(self.root),
            self.target,self.grant,lambda:self.current,lambda:self.now)
        self.addCleanup(item.close)
        return item

    def test_real_foreground_watch_borrows_same_exact_tmpfs_scope(self):
        from engine.python.selected_file_watch import SelectedFileWatch
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        watch=SelectedFileWatch(self.root,(self.target,),self.grant,lambda:self.current,
                                lambda *_:None,clock=lambda:self.now,notifications=True)
        self.addCleanup(watch.disable)
        item=watch.borrow_metadata_root()
        self.addCleanup(item.close)
        self.assertEqual(item.metadata(),_stamp(self.leaf.stat()))
        self.leaf.write_text("changed synthetic")
        self.assertEqual(item.metadata(),_stamp(self.leaf.stat()))
        self.assertEqual(watch.fetch_attempts,0)
        # Actual owner revocation synchronously fences the borrowed scope
        # before withdrawing mutable authority.
        watch.disable();self.current=None
        with self.assertRaises(boundary.MetadataUnavailable):item.metadata()
        self.assertEqual(item._root._fd,-1)

    def test_real_owner_worker_uses_fenced_projection_not_owner_resolver(self):
        from threading import get_ident
        from engine.python.selected_file_watch import SelectedFileWatch
        from engine.python.owner_metadata_lifecycle import OwnerMetadataLifecycle
        from engine.python.owner_metadata_runtime import OwnerMetadataRuntime
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        owner=get_ident()
        def resolve():
            self.assertEqual(get_ident(),owner,"worker used thread-bound owner resolver")
            return self.current
        watch=SelectedFileWatch(self.root,(self.target,),self.grant,resolve,
                                lambda *_:None,clock=lambda:self.now,notifications=True)
        self.addCleanup(watch.disable)
        borrowed=watch.borrow_metadata_root()
        self.addCleanup(borrowed.close)
        policy=OwnerMetadataLifecycle()
        runtime=OwnerMetadataRuntime(policy,lambda:self.now,resolve,lambda _:True)
        native=object()
        self.assertTrue(runtime.admit(borrowed,self.target.selected.stamp,self.grant,native))
        self.leaf.write_text("changed synthetic");self.now=60
        self.assertTrue(runtime.dispatch(native))
        worker=runtime._worker
        worker.thread.join(2)
        self.assertFalse(worker.thread.is_alive())
        self.assertTrue(runtime.poll_terminal(native))
        self.assertTrue(runtime.status()["selected_metadata_changed"])
        self.assertEqual(watch.fetch_attempts,0)
        # Exact owner fence before mutable authority changes; no content import.
        watch.disable();self.current=None
        self.assertEqual(runtime.authority_tick(native),"quiescent")
        self.assertFalse(runtime.status()["selected_metadata_changed"])
        self.assertTrue(runtime.inhibitor_releasable(native))
        self.assertEqual(borrowed._root._fd,-1)

    def test_real_tmpfs_separate_mount_positive_and_revoke(self):
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        item=self.capture()
        self.assertEqual(item.metadata(),_stamp(self.leaf.stat()))
        self.leaf.write_text("changed synthetic")
        self.assertEqual(item.metadata(),_stamp(self.leaf.stat()))
        self.current=None
        with self.assertRaises(boundary.MetadataUnavailable):
            item.metadata()
        self.assertEqual(item._fd,-1)

    def test_root_rename_and_symlink_replacement_refused(self):
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        item=self.capture()
        self.leaf.unlink();self.leaf.symlink_to("/dev/null")
        with self.assertRaises(boundary.MetadataUnavailable):
            item.metadata()
        self.assertEqual(item._fd,-1)
        self.leaf.unlink();self.leaf.write_text("synthetic")
        # New capture still binds the original selected stamp; not revived.
        with self.assertRaises(boundary.MetadataUnavailable):
            self.capture()

    def test_root_watch_loss_and_unknown_fs_close(self):
        with patch.object(boundary,"_filesystem",return_value=0x794c7630):
            with self.assertRaises(boundary.MetadataUnavailable):
                self.capture()
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        item=self.capture()
        item._notice.close()
        with self.assertRaises(boundary.MetadataUnavailable):
            item.metadata()
        self.assertEqual(item._fd,-1)

    def test_actual_root_move_refuses_even_if_returned(self):
        if boundary._filesystem(self.fd)!=boundary._TMPFS:
            self.skipTest("No actual tmpfs disposable mount.")
        item=self.capture()
        other=self.root.with_name(self.root.name+"-moved")
        self.root.rename(other)
        other.rename(self.root)
        with self.assertRaises(boundary.MetadataUnavailable):
            item.metadata()
        self.assertEqual(item._fd,-1)

    def test_mountinfo_hidden_ancestor_and_wrong_mount(self):
        dev=os.fstat(self.fd).st_dev
        pair=f"{os.major(dev)}:{os.minor(dev)}"
        text=(f"1 0 {pair} / / rw - tmpfs tmpfs rw\n"
              f"2 1 {pair} / /tmp rw - tmpfs tmpfs rw\n"
              f"3 2 {pair} / /tmp rw - tmpfs tmpfs rw\n"
              f"4 2 {pair} / /tmp/hidden rw - tmpfs tmpfs rw\n")
        with patch.object(boundary,"_kernel_text",return_value=text),patch.object(boundary,"_filesystem",return_value=boundary._TMPFS):
            boundary._current_mount("/tmp/visible",3,dev,self.fd)
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary._current_mount("/tmp/visible",2,dev,self.fd)
            with self.assertRaises(boundary.MetadataUnavailable):
                boundary._current_mount("/tmp/hidden/selected",4,dev,self.fd)
