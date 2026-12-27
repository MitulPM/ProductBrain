"""Source control tests; never create a privileged marker or real guest."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from engine.python import ordinary_suspend_barrier as barrier


class OrdinarySuspendBarrierTests(unittest.TestCase):
    def marker(self):
        value={"guest":barrier.SERIAL}
        for i,name in enumerate(("A","B"),1):
            value[name]={"workspace":f"c:{i}","incarnation":str(i)*32,"pid":i+5,"start":100+i,
                         "job":"build-find-"+str(i)*64,"phase":barrier.PHASES[name]}
        return value

    def test_default_real_workspace_no_marker_lookup(self):
        with patch.object(barrier.os,"open",side_effect=AssertionError("unrelated route touched marker")):
            self.assertIsNone(barrier.arm(SimpleNamespace(root=Path("/ordinary/owner")),"irrelevant"))

    def test_guest_fixed_path_missing_marker_does_not_arm(self):
        with patch.object(barrier,"_fixed_descriptor",return_value=("A",9,barrier.WORKSPACES["A"])), \
                patch.object(barrier.os,"open",side_effect=FileNotFoundError):
            self.assertIsNone(barrier.arm(SimpleNamespace(root=Path("/proc/self/fd/9")),"irrelevant"))

    def test_marker_shape_identity_and_no_extra_scope(self):
        original=self.marker()
        self.assertEqual(barrier._shape(json.dumps(original)),original)
        for field,bad in (("guest","elsewhere"),("phase","postclaim"),("job","arbitrary"),("pid",True),("start",0)):
            value=self.marker()
            if field=="guest":value[field]=bad
            else:value["A"][field]=bad
            with self.subTest(field=field),self.assertRaises(ValueError):
                barrier._shape(json.dumps(value))
        with self.assertRaises(ValueError):barrier._shape('{"guest":"x","guest":"y"}')

    def test_wrong_phase_never_opens_fifo(self):
        with patch.object(barrier.os,"open",side_effect=AssertionError("wrong phase attempted barrier")):
            barrier.Barrier("A",("A","x","y"),{"phase":"postcomplete"},9,barrier.WORKSPACES["A"]).at("postclaim")


    def test_real_directory_descriptor_exact_identity_and_move_refusal(self):
        import os,tempfile
        with tempfile.TemporaryDirectory() as tmp:
            workspace=Path(tmp)/"workspace";workspace.mkdir(mode=0o700)
            fd=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY)
            try:
                with patch.object(barrier,"WORKSPACES",{"A":workspace}),patch.object(barrier,"UID",os.getuid()):
                    handle=Path(f"/proc/self/fd/{fd}")
                    self.assertEqual(barrier._fixed_descriptor(handle),("A",fd,workspace))
                    self.assertIsNone(barrier._fixed_descriptor(workspace))
                    self.assertEqual(barrier._verify_descriptor(fd,workspace).st_ino,workspace.stat().st_ino)
                    workspace.rename(Path(tmp)/"renamed");workspace.mkdir(mode=0o700)
                    self.assertIsNone(barrier._fixed_descriptor(handle))
                    with self.assertRaises(ValueError):barrier._verify_descriptor(fd,workspace)
            finally:os.close(fd)
