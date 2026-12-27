import os
from pathlib import Path
import tempfile
import unittest
from scripts.b1_guest_suspend import native_logind_transport as n


class NativeLogindTransportTest(unittest.TestCase):
    def item(self):
        return {"candidate": "a"*40, "tree": "b"*40, "kind": n.KIND,
                "source_sha256": "c"*64, "binary_sha256": "d"*64, "binary_size": 64}

    def test_exact_canonical_manifest(self):
        row = self.item()
        raw = n.canonical(row)
        self.assertEqual(n.manifest(raw, n.digest(raw)), row)
        for mutate in ({"binary_size": True}, {"binary_size": n.CAP+1}, {"tree": "b"*39},
                       {"kind": "active"}, {"extra": 1}):
            changed = n.canonical({**row, **mutate})
            with self.assertRaises(n.Held):
                n.manifest(changed, n.digest(changed))
        for changed in (raw+b"\n", raw[:-1]+b',"kind":"read_only_native_preflight_v1"}'):
            with self.assertRaises(n.Held):
                n.manifest(changed, n.digest(changed))
        with self.assertRaises(n.Held):
            n.manifest(raw, "e"*64)

    def test_source_binds_each_exact_path(self):
        blobs = {path: path.encode() for path in n.SOURCES}
        exact = n.source_digest(blobs.__getitem__)
        for path in n.SOURCES:
            changed = dict(blobs)
            changed[path] += b"x"
            self.assertNotEqual(n.source_digest(changed.__getitem__), exact)

    def test_inode_and_byte_guards(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root)/"native"
            binary = b"\x7fELF\x02\x01" + b"\0"*12 + b"\x3e\0" + b"\0"*44
            file.write_bytes(binary)
            file.chmod(0o555)
            sha = n.digest(binary)
            self.assertEqual(n.bind_binary(file,sha,len(binary),owner=os.getuid()), binary)
            for expected, owner in (("a"*64,os.getuid()),(sha,os.getuid()+1)):
                with self.assertRaises(n.Held):
                    n.bind_binary(file,expected,len(binary),owner=owner)
            link = Path(root)/"link"
            link.symlink_to(file)
            with self.assertRaises(n.Held):
                n.bind_binary(link,sha,len(binary),owner=os.getuid())
            link.unlink();os.link(file,link)
            with self.assertRaises(n.Held):
                n.bind_binary(file,sha,len(binary),owner=os.getuid())

    def test_terminal_result_never_claims_monitor(self):
        args = (0,b"PB_GIO_PREFLIGHT=read_only_closed\n",b"")
        row = n.result(*args,group_terminal=True,cleanup_complete=True)
        self.assertFalse(row["qualifies_product"])
        self.assertFalse(row["inhibitor_acquired"])
        for group, cleanup in ((False,True),(True,False)):
            with self.assertRaises(n.Held):
                n.result(*args,group_terminal=group,cleanup_complete=cleanup)
        for bad in ((1,args[1],b""),(0,args[1]+b"extra",b""),(0,args[1],b"warning")):
            with self.assertRaises(n.Held):
                n.result(*bad,group_terminal=True,cleanup_complete=True)

class GuestGuardTest(unittest.TestCase):
    def test_guard_must_precede_any_path_or_block_action(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import native_logind_guest as g
        with (patch.object(g,"require_guest",side_effect=n.Held("wrong guest")),
              patch.object(g,"mounted_private_iso") as mount,
              patch.object(g,"private_write") as write,
              patch.object(g,"command") as command,
              patch.object(g,"ROOT") as root):
            with self.assertRaises(n.Held):
                g.run("e"*64,"a"*40,"b"*40,"c"*64)
            root.mkdir.assert_not_called()
            mount.assert_not_called()
            write.assert_not_called()
            command.assert_not_called()

    def test_bad_identity_fails_before_creation(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import native_logind_guest as g
        with (patch.object(g,"require_guest"),patch.object(g,"ROOT") as root):
            with self.assertRaises(n.Held):
                g.run("e"*63,"a"*40,"b"*40,"c"*64)
            root.mkdir.assert_not_called()

class HostTransportGuardTest(unittest.TestCase):
    def test_no_opt_in_no_host_or_file_action(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import host
        with (patch.dict(os.environ,{},clear=True),
              patch.object(host,"guard") as guard,
              patch.object(n,"Path") as path):
            with self.assertRaises(n.Held):
                n.create_iso(None,None,"a"*40,"b"*40)
            guard.assert_not_called()
            path.assert_not_called()


class DelayProbeGuardTest(unittest.TestCase):
    def test_distinct_no_work_receipt_and_terminal_required(self):
        args=(0,b"PB_GIO_DELAY=no_work_lease_closed\n",b"")
        row=n.delay_result(*args,group_terminal=True,cleanup_complete=True)
        self.assertTrue(row["inhibitor_acquired"] and row["inhibitor_released"])
        for name in ("monitoring_enabled","owner_worker_exercised","sleep_exercised","qualifies_product"):
            self.assertIs(row[name],False)
        with self.assertRaises(n.Held):n.result(*args,group_terminal=True,cleanup_complete=True)
        for altered in ((1,args[1],b""),(0,b"PB_GIO_PREFLIGHT=read_only_closed\n",b""),(0,args[1],b"err")):
            with self.assertRaises(n.Held):n.delay_result(*altered,group_terminal=True,cleanup_complete=True)
        with self.assertRaises(n.Held):n.delay_result(*args,group_terminal=False,cleanup_complete=True)
    def test_delay_is_hard_disabled_and_requires_exact_prior(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import native_logind_guest as g
        identity=("e"*64,"a"*40,"b"*40,"c"*64)
        prior={**n.result(0,b"PB_GIO_PREFLIGHT=read_only_closed\n",b"",group_terminal=True,cleanup_complete=True),
               "candidate":identity[1],"tree":identity[2],"manifest_sha256":identity[0],
               "source_sha256":identity[3],"binary_sha256":"d"*64}
        with (patch.object(g,"require_guest"),patch.object(g,"ROOT") as root):
            with self.assertRaises(n.Held):g.run(*identity,delay=True,prior=prior)
            with patch.object(g,"REVIEWED_NO_WORK_DELAY",True):
                for bad in (None,{**prior,"actual_read_only":1},{**prior,"candidate":"f"*40},{**prior,"binary_sha256":""}):
                    with self.assertRaises(n.Held):g.run(*identity,delay=True,prior=bad,reviewed=True)
            root.mkdir.assert_not_called()
