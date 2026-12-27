"""Pure future orchestration guards; never acquire, launch, mount or boot."""
from pathlib import Path
from unittest import TestCase,mock
from scripts.b1_guest_suspend import host,guest,native_logind_transport as transport,native_logind_guest


class NativeGioOrchestrationTests(TestCase):
    def binding(self):
        row={"candidate":"a"*40,"tree":"b"*40,"source_sha256":"c"*64,
             "binary_sha256":"d"*64,"binary_size":64,"kind":transport.KIND}
        return row,transport.digest(transport.canonical(row))

    def test_default_off_and_explicit_env_cannot_run(self):
        with mock.patch.dict(host.os.environ,{},clear=True):self.assertFalse(host.native_gio_requested())
        with mock.patch.dict(host.os.environ,{"PB_B1_NATIVE_GIO_PREFLIGHT_REVIEWED":"1"},clear=True):
            with mock.patch.object(host,"NATIVE_GIO_ORCHESTRATION_REVIEWED",False):
                with self.assertRaises(RuntimeError):host.native_gio_requested()
            self.assertTrue(host.native_gio_requested())

    def test_exact_optional_args_and_iso_only_when_requested(self):
        binding=self.binding();source="f"*64;package="e"*64
        self.assertEqual(guest.parse_guest_arguments([source]),([source],None))
        self.assertEqual(guest.parse_guest_arguments([source,package,"ordinary"]),([source,package,"ordinary"],None))
        args=[source,package,"ordinary"]+host.gio_suffix(binding).split()
        old,gio=guest.parse_guest_arguments(args)
        self.assertEqual(old,[source,package,"ordinary"])
        self.assertEqual(gio,(binding[1],"a"*40,"b"*40,"c"*64,"d"*64))
        for bad in (args[:-1],args+["extra"],args[:-1]+["bad"],[source,"ordinary"]):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):guest.parse_guest_arguments(bad)
        cmd=host.fixture_bootcmd(source,package,True,binding)
        self.assertIn(" ordinary gio "+binding[1],cmd)
        self.assertNotIn("native-logind.iso"," ".join(host.qemu_args(Path("/tmp/private"))))
        self.assertIn("readonly=on"," ".join(host.qemu_args(Path("/tmp/private"),gio=True)))
        self.assertIn("native-logind.iso"," ".join(host.qemu_args(Path("/tmp/private"),gio=True)))

    def test_only_exact_guest_projection_emits_pass(self):
        row,expected=self.binding();gio=(expected,row["candidate"],row["tree"],row["source_sha256"],row["binary_sha256"])
        result={"state":"read_only_native_preflight_closed","actual_read_only":True,"inhibitor_acquired":False,
                "monitoring_enabled":False,"qualifies_product":False,"candidate":row["candidate"],"tree":row["tree"],
                "manifest_sha256":expected,"source_sha256":row["source_sha256"],"binary_sha256":row["binary_sha256"]}
        with mock.patch.object(native_logind_guest,"run",return_value=result),mock.patch.object(guest,"diagnostic") as emit:
            guest.optional_native_gio(gio);emit.assert_called_once_with("NATIVE_GIO_PREFLIGHT_PASS "+expected)
        for changed in ({"qualifies_product":True},{"actual_read_only":1},{"inhibitor_acquired":0}):
            with mock.patch.object(native_logind_guest,"run",return_value={**result,**changed}),mock.patch.object(guest,"diagnostic") as emit:
                guest.optional_native_gio(gio);emit.assert_called_once_with("NATIVE_GIO_PREFLIGHT_HELD "+expected)

    def test_exact_terminal_lines_duplicate_conflict_partial_refused(self):
        markers=host.gio_markers(self.binding());p=markers["native_gio_pass"];h=markers["native_gio_held"]
        for chunks,expected in (([p[:15],p[15:]+b"\r\n",b""],"read_only_native_preflight_closed"),
                                ([p+b"\n"+p+b"\n",b""],"held"),([p+b"\n"+h+b"\n",b""],"held"),
                                ([p,b""],"held"),([p+b"extra\n",b""],"held"),([h+b"\n",b""],"held")):
            sock=mock.Mock();sock.recv.side_effect=chunks;trace=host.BootTrace(sock,markers);trace.reader.join(2)
            self.assertEqual(host.optional_gio_result(trace),expected)
