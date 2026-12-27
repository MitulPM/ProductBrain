import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.b1_guest_suspend import protected_recipient_terminal as term
from scripts.b1_guest_suspend import protected_recipient_service as svc
from scripts.b1_guest_suspend import protected_recipient_isolation as iso


class TerminalContract(unittest.TestCase):
    def test_exact_terminal_and_forced_refusal(self):
        row=dict(launcher_code=0,launcher_terminal=True,main_terminal=True,helper_terminal=True,
                 forced=False,unit_inactive=True,cgroup_terminal=True,root_removed=True,socket_removed=True)
        result=term.terminal_receipt(**row)
        self.assertFalse(result["qualifies_recipient"])
        for key in row:
            wrong=1 if key=="launcher_code" else not row[key]
            with self.assertRaises(svc.Held):term.terminal_receipt(**{**row,key:wrong})

    def test_exact_unit_incarnation(self):
        invocation="a"*32
        raw=("MainPID=0\nActiveState=inactive\nControlGroup="+iso.CGROUP+
             "\nInvocationID="+invocation+"\nLoadState=loaded\n").encode()
        self.assertTrue(term.unit_terminal(raw,invocation))
        for bad in (raw.replace(b"inactive",b"failed"),raw.replace(b"MainPID=0",b"MainPID=42"),
                    raw.replace(invocation.encode(),b"b"*32),raw.replace(iso.CGROUP.encode(),b"/foreign")):
            with self.assertRaises(svc.Held):term.unit_terminal(bad,invocation)
        absent=b"MainPID=0\nActiveState=inactive\nControlGroup=\nInvocationID=\nLoadState=not-found\n"
        self.assertTrue(term.unit_terminal(absent,invocation))
        self.assertTrue(term.unit_absent(absent))
        self.assertFalse(term.unit_absent(absent.replace(b"not-found",b"loaded")))

    def test_cgroup_exact_empty_and_mount_refusal(self):
        self.assertTrue(term.cgroup_empty("populated 0\nfrozen 0\n"))
        for bad in ("populated 1\nfrozen 0","populated 0","populated 0\nfrozen 1"):
            with self.assertRaises(svc.Held):term.cgroup_empty(bad)
        root=Path("/opt/pb-protected-recipient")
        line="1 0 0:1 / /opt ro - ext4 none ro"
        self.assertTrue(term.no_mounts(line,root))
        for mount in (str(root),str(root)+"/data",str(root)+"\\040"):
            with self.assertRaises(svc.Held):
                term.no_mounts(line+"\n2 0 0:2 / "+mount+" ro - tmpfs none ro",root)

    def test_no_live_cleanup_when_disabled(self):
        with patch.object(svc,"stock_guest_guard") as guard,patch.object(term.os,"open") as opened:
            with self.assertRaises(svc.Held):term.cleanup_root({},None)
            guard.assert_not_called();opened.assert_not_called()
