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

    def test_delay_explicit_same_package_seed_and_admission(self):
        row,expected=self.binding();binding=(row,expected,True)
        prefix=['f'*64,'e'*64,'ordinary'];args=prefix+host.gio_suffix(binding).split()
        self.assertEqual(guest.parse_guest_arguments(args),(prefix,(expected,row['candidate'],row['tree'],row['source_sha256'],row['binary_sha256'],True)))
        with self.assertRaises(RuntimeError):guest.parse_guest_arguments([prefix[0]]+host.gio_suffix(binding).split())
        for bad in ((row,expected,False),(row,expected,1)):
            with self.assertRaises(RuntimeError):host.gio_suffix(bad)
        with mock.patch.dict(host.os.environ,{},clear=True):self.assertFalse(host.native_delay_requested())
        env={'PB_B1_NATIVE_GIO_DELAY_REVIEWED':'1','PB_B1_NATIVE_GIO_PREFLIGHT_REVIEWED':'1','PB_OPTIONAL_MANDATORY_OUTCOME':'success','PB_B1_ORDINARY_SUSPEND_REVIEWED':'1'}
        with mock.patch.dict(host.os.environ,env,clear=True):self.assertTrue(host.native_delay_requested())
        for missing in ('PB_B1_NATIVE_GIO_PREFLIGHT_REVIEWED','PB_OPTIONAL_MANDATORY_OUTCOME','PB_B1_ORDINARY_SUSPEND_REVIEWED'):
            with mock.patch.dict(host.os.environ,{k:v for k,v in env.items() if k!=missing},clear=True):
                with self.assertRaises(RuntimeError):host.native_delay_requested()

    def test_delay_never_erases_read_only_and_requires_prior(self):
        row,expected=self.binding();gio=(expected,row['candidate'],row['tree'],row['source_sha256'],row['binary_sha256'],True)
        prior={**transport.result(0,b'PB_GIO_PREFLIGHT=read_only_closed\n',b'',group_terminal=True,cleanup_complete=True),
               'candidate':row['candidate'],'tree':row['tree'],'manifest_sha256':expected,'source_sha256':row['source_sha256'],'binary_sha256':row['binary_sha256']}
        result={**prior,'state':'no_work_native_delay_lease_closed','inhibitor_acquired':True,'inhibitor_released':True,'owner_worker_exercised':False,'sleep_exercised':False}
        for second,terminal in ((result,'PASS'),(RuntimeError(),'HELD'),({**result,'inhibitor_released':1},'HELD')):
            with mock.patch.object(native_logind_guest,'run',side_effect=[prior,second]) as run,mock.patch.object(guest,'diagnostic') as emit:
                guest.optional_native_gio(gio)
                self.assertEqual(emit.call_args_list,[mock.call('NATIVE_GIO_PREFLIGHT_PASS '+expected),mock.call('NATIVE_GIO_DELAY_'+terminal+' '+expected)])
                self.assertEqual(run.call_args_list,[mock.call(*gio[:4]),mock.call(*gio[:4],delay=True,prior=prior,reviewed=True)])
        with mock.patch.object(native_logind_guest,'run',return_value={**prior,'inhibitor_acquired':True}) as run,mock.patch.object(guest,'diagnostic') as emit:
            guest.optional_native_gio(gio);run.assert_called_once();emit.assert_called_once_with('NATIVE_GIO_PREFLIGHT_HELD '+expected)

    def test_delay_terminal_order_duplicate_and_hold_preserves_read_only(self):
        row,expected=self.binding();markers=host.gio_markers((row,expected,True));p=markers['native_gio_pass'];d=markers['native_gio_delay_pass'];h=markers['native_gio_delay_held']
        for lines,read_only,delay_state in (([p,d],'read_only_native_preflight_closed','no_work_native_delay_lease_closed'),
             ([p,h],'read_only_native_preflight_closed','held'),([p],'read_only_native_preflight_closed','held'),
             ([d,p],'read_only_native_preflight_closed','held'),([p,d,d],'read_only_native_preflight_closed','held'),
             ([p,d,h],'read_only_native_preflight_closed','held'),([p,p,d],'held','held')):
            sock=mock.Mock();sock.recv.side_effect=[b'\n'.join(lines)+b'\n',b''];trace=host.BootTrace(sock,markers);trace.reader.join(2)
            self.assertEqual(host.optional_gio_result(trace),read_only);self.assertEqual(host.optional_delay_result(trace),delay_state)
