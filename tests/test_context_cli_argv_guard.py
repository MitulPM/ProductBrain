"""Exercise the installed CLI witness's fail-closed argv wait."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from smoke_linux_draft import verify_blocked_argv


class ContextCliArgvGuardTests(unittest.TestCase):
    args = ["/usr/bin/productbrain", "context", "read"]
    exact = b"/usr/bin/productbrain\0context\0read\0"

    def test_only_empty_exec_transition_is_retried(self):
        child = Mock(pid=123)
        child.poll.return_value = None
        with patch("smoke_linux_draft.Path.read_bytes", side_effect=[b"", self.exact]) as read:
            verify_blocked_argv(child, self.args, b"private-token")
            self.assertEqual(read.call_count, 2)

    def test_nonempty_wrong_or_secret_is_never_retried(self):
        child = Mock(pid=123)
        child.poll.return_value = None
        for wrong in (b"/usr/bin/productbrain\0context\0read\0private-token\0",
                      b"/unrelated/context\0read\0", b"/usr/bin/productbrain\0context\0"):
            with self.subTest(wrong=wrong), patch("smoke_linux_draft.Path.read_bytes", side_effect=[wrong, self.exact]) as read:
                with self.assertRaisesRegex(AssertionError, "Unexpected arguments"):
                    verify_blocked_argv(child, self.args, b"private-token")
                self.assertEqual(read.call_count, 1)

    def test_empty_or_exit_fails_closed(self):
        child = Mock(pid=123)
        child.poll.return_value = None
        with patch("smoke_linux_draft.Path.read_bytes", return_value=b""):
            with self.assertRaisesRegex(AssertionError, "Could not observe"):
                verify_blocked_argv(child, self.args, b"private-token", timeout=0)
        child.poll.return_value = 0
        with patch("smoke_linux_draft.Path.read_bytes") as read:
            with self.assertRaisesRegex(AssertionError, "Could not observe"):
                verify_blocked_argv(child, self.args, b"private-token")
            read.assert_not_called()

    def test_real_proc_read_precedes_stdin(self):
        args = ["/bin/cat", "-"]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as child:
            verify_blocked_argv(child, args, b"private-marker")
            out, err = child.communicate(b"private-marker", timeout=2)
            self.assertEqual((child.returncode, out, err), (0, b"private-marker", b""))
