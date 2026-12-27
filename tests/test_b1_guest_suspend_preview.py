"""Source checks only; never boot a guest, acquire an image or use host sleep."""
import importlib.util
import hashlib
import io
import json
import queue
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name, ROOT/'scripts/b1_guest_suspend'/f'{name}.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
host=module('host');guest=module('guest')

class GuestSourceGuardTests(unittest.TestCase):
    def test_signed_filename_and_stock_package_inventory(self):
        digest='a'*64
        signed=f'{digest} *{host.IMAGE_NAME}\n{digest}  {host.IMAGE_MANIFEST}\n'
        self.assertEqual(host.image_hash(signed),digest)
        self.assertEqual(host.image_hash(signed,host.IMAGE_MANIFEST),digest)
        for invalid in ('../image', 'other.img'):
            with self.assertRaises(RuntimeError):host.image_hash(signed,invalid)
        with self.assertRaises(RuntimeError):host.image_hash(signed+f'{digest} *{host.IMAGE_NAME}\n')
        packages='\n'.join(f'{name} 1' for name in ('python3','python3-dbus','python3-gi','systemd','dbus','cloud-init'))
        self.assertTrue(host.stock_guest_packages(packages));self.assertFalse(host.stock_guest_packages(packages.replace('python3-dbus 1','')))
    def test_fixed_guest_schema_strict_positive_and_negative(self):
        phase='fixture_pass';record={'phase':phase,**{k:True for k in host.PHASES[phase]}}
        record.update(suspend_ms=70000,kernel_success_delta=1,cycle_id="a"*64)
        wire=lambda row:b'PB_GUEST_SUSPEND '+json.dumps(row).encode()
        self.assertEqual(host.parse_record(wire(record))[0],phase)
        for modified in ({**record,'suspend_ms':0},{**record,'one_effect_per_job':False},{**record,'untrusted':'no'},
                         {k:v for k,v in record.items() if k!='journals_unchanged'}):
            with self.assertRaises(RuntimeError):host.parse_record(wire(modified))
        with self.assertRaises(RuntimeError):host.parse_record(b'PB_GUEST_SUSPEND {"phase":"fixture_pass","phase":"fixture_ready"}')
        self.assertEqual(host.parse_record(wire({'phase':'failed','stage':'calibration'})),('failed',{'stage':'calibration'}))
        with self.assertRaises(RuntimeError):host.parse_record(wire({'phase':'failed','stage':'arbitrary'}))
    def test_terminal_cleanup_requires_explicit_completion_and_exact_eof(self):
        value={"cycle_id":"a"*64,"cleanup_complete":True}
        complete=b"PB_GUEST_SUSPEND "+json.dumps({"phase":"fixture_complete",**value}).encode()+b"\n"
        serial=host.Serial(io.BytesIO(complete));self.assertEqual(serial.expect("fixture_complete",1),value);serial.finish(1)
        for extra in (b'unexpected text\n',complete,b'PB_GUEST_SUSPEND {"phase":"failed","stage":"fixture"}\n'):
            serial=host.Serial(io.BytesIO(complete+extra));serial.expect('fixture_complete',1)
            with self.assertRaises(RuntimeError):serial.finish(1)

    def test_optional_broker_is_post_complete_and_held_independent(self):
        flags={"broker_control_held":False,"broker_control_pass":True,
               "capped":False,"read_error":False,"eof":False}
        trace=Mock();trace.flags.return_value=flags
        self.assertEqual(host.optional_broker_result(trace,1),"synthetic_controls_observed")
        for key in ("broker_control_held","capped","read_error"):
            trace.flags.return_value={**flags,key:True}
            self.assertEqual(host.optional_broker_result(trace,1),"held")
        trace.flags.side_effect=RuntimeError("optional fault")
        self.assertEqual(host.optional_broker_result(trace,1),"held")
        source=(ROOT/"scripts/b1_guest_suspend/guest.py").read_text().split("def main():",1)[1]
        self.assertLess(source.index('emit("fixture_complete"'),source.index("optional_broker_control()"))
        self.assertNotIn("broker",str(host.PHASES))
        self.assertNotIn("broker",str(host.QMP_METHODS))

    def test_broker_held_fixed_phase_requires_exact_one_of_each(self):
        trace=Mock();trace.flags.return_value={"capped":False,"read_error":False,"broker_control_pass":False,
                                              "broker_control_held":True,"broker_stage_first_fd_transfer":True,
                                              "broker_service_service_ready":True}
        self.assertEqual(host.broker_failure_detail(trace),{"stage":"first_fd_transfer","service_stage":"service_ready"})
        for field in ("capped","read_error","broker_control_pass","broker_stage_terminal_pidfd"):
            flags=dict(trace.flags.return_value);flags[field]=True;trace.flags.return_value=flags
            self.assertEqual(host.broker_failure_detail(trace),{"stage":"unknown","service_stage":"none"})
        self.assertIn(b"PB_B1_BOOT BROKER_CONTROL_HELD_STAGE_FIRST_FD_TRANSFER",host.BOOT_MARKERS.values())

    def test_stock_and_media_stage_markers_cannot_qualify(self):
        expected="a"*64
        markers=host.startup_media_markers(host.BOOT_MARKERS,(None,expected,None,None))
        sock=Mock()
        sock.recv.side_effect=[b"PB_B1_BOOT STOCK_ACTUATOR_HELD_STAGE_OBSERVE_MOUNTS\r",b"\n",
            b"private PB_B1_BOOT STOCK_ACTUATOR_PASS\n",
            b"PB_B1_BOOT STOCK_ACTUATOR_HELD\n",
            b"PB_B1_BOOT STARTUP_MEDIA_HELD_STAGE_LOCK "+expected.encode()+b"\n",
            b"PB_B1_BOOT STARTUP_MEDIA_PASS "+b"b"*64+b"\n",
            b"PB_B1_BOOT STARTUP_MEDIA_HELD "+expected.encode()+b"\n",b""]
        trace=host.BootTrace(sock,markers);trace.reader.join(2)
        self.assertTrue(trace.flags()["stock_stage_observe_mounts"])
        self.assertTrue(trace.flags()["media_stage_lock"])
        self.assertEqual(trace.stock_snapshot(),({"stock_actuator_pass":0,"stock_actuator_held":1},False,True))
        self.assertEqual(trace.media_snapshot(),({"startup_media_pass":0,"startup_media_held":1},False,True))

    def test_broker_exact_line_prefix_split_and_terminal_wait(self):
        sock=Mock()
        sock.recv.side_effect=[b"PB_B1_BOOT BROKER_CONTROL_HELD_STAGE_FIRST_FD_TRANSFER\r",
                               b"\nPB_B1_BOOT BROKER_CONTROL_HELD_SERVICE_SERVICE_READY\n",
                               b"private-canary PB_B1_BOOT BROKER_CONTROL_HELD\n",
                               b"PB_B1_BOOT BROKER_CONTROL_HELD_SUFFIX\n",
                               b"PB_B1_BOOT BROKER_CONTROL_HELD",b""]
        partial=host.BootTrace(sock);partial.reader.join(2)
        flags=partial.flags()
        self.assertTrue(flags["broker_stage_first_fd_transfer"])
        self.assertTrue(flags["broker_service_service_ready"])
        self.assertFalse(flags["broker_control_held"])
        self.assertNotIn("private-canary",str(flags))
        self.assertEqual(host.broker_failure_detail(partial),{"stage":"unknown","service_stage":"none"})
        sock=Mock()
        sock.recv.side_effect=[b"PB_B1_BOOT BROKER_CONTROL_HELD_STAGE_FIRST_FD_TRANSFER\n",
                               b"PB_B1_BOOT BROKER_CONTROL_HELD_SERVICE_SERVICE_READY\r\n",
                               b"PB_B1_BOOT BROKER_CONTROL_HE",b"LD\r",b"\n",b""]
        complete=host.BootTrace(sock);complete.reader.join(2)
        self.assertTrue(complete.flags()["broker_control_held"])
        self.assertEqual(host.broker_failure_detail(complete),{"stage":"first_fd_transfer","service_stage":"service_ready"})
        trace=Mock()
        trace.flags.side_effect=[{**flags,"eof":False},complete.flags()]
        self.assertEqual(host.optional_broker_result(trace,1),"held")
        self.assertEqual(trace.flags.call_count,2)

    def test_broker_held_exit_zero_and_wrapper_fixed_reasons(self):
        from types import SimpleNamespace
        held={"state":"held","stage":"first_fd_transfer","service_stage":"service_ready"}
        for rc in (0,1):
            result=SimpleNamespace(stdout=json.dumps(held).encode(),returncode=rc)
            self.assertEqual(guest.broker_result_projection(result,host.BROKER_STAGES,host.BROKER_SERVICE_STAGES),
                             ("first_fd_transfer","service_ready"))
        for raw,rc,reason in ((b"",1,"wrapper_empty"),(b"private canary",0,"wrapper_malformed"),
                              (b"x"*1025,0,"wrapper_oversized"),(b"{}",1,"wrapper_nonzero"),
                              (b'{"state":"held","state":"held"}',0,"wrapper_malformed")):
            detail=guest.broker_result_projection(SimpleNamespace(stdout=raw,returncode=rc),
                                                     host.BROKER_STAGES,host.BROKER_SERVICE_STAGES)
            self.assertEqual(detail,(reason,"none"))

    def test_packaged_policy_interval_overlaps_only_independent_startup(self):
        import inspect
        source=inspect.getsource(guest.run_fixture)
        # Structural source regression, not actual clock or guest proof.
        ordered=('grant={"token":"initial","expires":0}',"policy.opt_in(scope,now())",
                 'deadline=policy.status()["next"]',"packaged.start(diagnostic)","ordinary.start()",
                 "while now()<deadline:",'grant["expires"]=now()+60_000',
                 "policy.prepare(now(),resolve)","selected_source(root)","packaged.prepare(diagnostic)",
                 "old.start()","ordinary.prepare()",'sleep_cycle("combined"')
        offsets=[source.index(value) for value in ordered]
        self.assertEqual(offsets,sorted(offsets))
        self.assertIn("CLOCK_BOOTTIME",source)
        self.assertIn('not policy.dispatch(check,now(),resolve,reads.append)',source)
        self.assertIn('policy.prepare(now(),resolve) is None and not reads',source)

    def test_packaged_timing_exact_fixed_markers_no_timeout_change(self):
        sock=Mock()
        sock.recv.side_effect=[b"PB_B1_BOOT PACKAGED_FIXTURE_STAGE_POLICY_INTERVAL_STARTED\n",
                              b"PB_B1_BOOT PACKAGED_FIXTURE_STAGE_POLICY_HALF\r",b"\n",
                              b"unknown PB_B1_BOOT PACKAGED_FIXTURE_STAGE_POLICY_READY\n",b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        self.assertEqual(set(trace.packaged_timing()),{"packaged_fixture_policy_interval_started","packaged_fixture_policy_half"})
        self.assertFalse(trace.flags()["packaged_fixture_policy_ready"])
        trace.close()

    def test_packaged_readiness_extension_exact_recent_and_outer_reserve(self):
        import time
        for recent,status,remaining,expected in ((True,"running",240,60),(True,"running",215,45),
                (True,"running",184,None),(False,"running",240,None),(True,"paused",240,None)):
            trace=Mock();trace.recent_packaged_progress.return_value=recent
            qmp=Mock();qmp.execute.return_value={"status":status}
            serial=Mock();serial.expect.side_effect=[queue.Empty(),{"cycle_id":"a"*64}]
            # Synthetic host budget test only, no guest clock or S3.
            with patch.object(host.time,"monotonic",return_value=100):
                if expected is not None:
                    self.assertEqual(host.calibration_ready(qmp,serial,{},trace,100+remaining),{"cycle_id":"a"*64})
                    self.assertEqual([x.args for x in serial.expect.call_args_list],
                                     [("calibration_ready",300),("calibration_ready",expected)])
                else:
                    with self.assertRaisesRegex(RuntimeError,"record absent"):
                        host.calibration_ready(qmp,serial,{},trace,100+remaining)
                    serial.expect.assert_called_once_with("calibration_ready",300)
        trace=Mock();trace.recent_packaged_progress.return_value=True
        qmp=Mock();qmp.execute.return_value={"status":"running"}
        serial=Mock();serial.expect.side_effect=[queue.Empty(),queue.Empty()]
        with patch.object(host.time,"monotonic",return_value=100):
            with self.assertRaisesRegex(RuntimeError,"record absent"):
                host.calibration_ready(qmp,serial,{},trace,340)
        self.assertEqual(serial.expect.call_count,2)

    def test_packaged_progress_requires_exact_order_half_and_no_hold(self):
        sock=Mock();sock.recv.side_effect=[b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        stages=("packaged_fixture_policy_interval_started","packaged_fixture_start",
                "packaged_fixture_initialized","packaged_fixture_policy_wait","packaged_fixture_policy_half")
        with trace.lock:
            trace.eof=False
            for name in ("payload_verified","deep_selected","root_ok","no_nic_ok"):trace.seen[name]=True
            trace.packaged_first=dict(zip(stages,(264.854,264.9,286.428,286.462,295.474)))
        with patch.object(host.time,"monotonic",return_value=300):
            self.assertTrue(trace.recent_packaged_progress())
            with trace.lock:trace.packaged_first.pop(stages[-1])
            self.assertFalse(trace.recent_packaged_progress())
            with trace.lock:trace.packaged_first[stages[-1]]=295.474;trace.seen["fixture_unit_held"]=True
            self.assertFalse(trace.recent_packaged_progress())
            with trace.lock:trace.seen["fixture_unit_held"]=False;trace.packaged_first[stages[-1]]=230
            self.assertFalse(trace.recent_packaged_progress())
        with trace.lock:trace.packaged_first[stages[-1]]=295.474
        with patch.object(host.time,"monotonic",return_value=326):
            self.assertFalse(trace.recent_packaged_progress())
        trace.close()

    def test_source_readiness_extension_is_one_bounded_attempt_only(self):
        import queue
        for packaged,recent,status,allowed in ((None,True,"running",True),(None,False,"running",False),
                                                (None,True,"paused",False),({"package":True},True,"running",False)):
            trace=Mock();trace.recent_source_progress.return_value=recent
            qmp=Mock();qmp.execute.return_value={"status":status}
            serial=Mock();serial.expect.side_effect=[queue.Empty(),{"cycle_id":"a"*64}]
            if allowed:
                self.assertEqual(host.calibration_ready(qmp,serial,packaged,trace),{"cycle_id":"a"*64})
                self.assertEqual([x.args for x in serial.expect.call_args_list],[("calibration_ready",300),("calibration_ready",60)])
            else:
                with self.assertRaisesRegex(RuntimeError,"record absent"):
                    host.calibration_ready(qmp,serial,packaged,trace)
                serial.expect.assert_called_once_with("calibration_ready",300)
        serial=Mock();serial.expect.side_effect=[queue.Empty(),queue.Empty()]
        trace=Mock();trace.recent_source_progress.return_value=True
        qmp=Mock();qmp.execute.return_value={"status":"running"}
        with self.assertRaisesRegex(RuntimeError,"record absent"):host.calibration_ready(qmp,serial,None,trace)
        self.assertEqual(serial.expect.call_count,2)
        serial=Mock();serial.expect.side_effect=RuntimeError("guest held at fixture")
        with self.assertRaisesRegex(RuntimeError,"guest held"):host.calibration_ready(qmp,serial,None,trace)
        serial.expect.assert_called_once_with("calibration_ready",300)

    def test_source_progress_projection_exact_and_recent_only(self):
        import time
        sock=Mock()
        sock.recv.side_effect=[b"PB_B1_BOOT PAYLOAD_VERIFIED\nPB_B1_BOOT DEEP_SELECTED\n",
                               b"PB_B1_BOOT SOURCE_FIXTURE_STAGE_POLICY_WAIT\r",b"\n",
                               b"unknown PB_B1_BOOT SOURCE_FIXTURE_STAGE_POLICY_HALF\n",
                               b"PB_B1_BOOT SOURCE_FIXTURE_STAGE_POLICY_READY_SUFFIX\n",b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        self.assertEqual(set(trace.source_timing()),{"source_fixture_policy_wait"})
        self.assertFalse(trace.recent_source_progress()) # EOF is never live
        with trace.lock:trace.eof=False
        self.assertTrue(trace.recent_source_progress())
        with trace.lock:trace.source_first["source_fixture_policy_wait"]=time.monotonic()-76
        self.assertFalse(trace.recent_source_progress())
        trace.close()

    def test_boot_trace_is_bounded_receive_only_and_redacted(self):
        sock=Mock()
        sock.recv.side_effect=[b"private-canary PB_B1_",b"BOOT RUNCMD\n",
            b"x"*host.MAX_SERIAL,b"PB_B1_BOOT SCRIPT",b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        flags=trace.flags()
        self.assertTrue(flags["runcmd"]);self.assertFalse(flags["script"])
        self.assertTrue(flags["capped"]);self.assertTrue(flags["eof"])
        self.assertTrue(all(type(value) is bool for value in flags.values()))
        self.assertNotIn("private-canary",str(flags))
        sock.send.assert_not_called();sock.sendall.assert_not_called()
        trace.close()
    def test_exact_qemu_boot_target_and_receive_only_firmware(self):
        args=host.qemu_args(Path("/tmp/disposable"))
        self.assertIn("virtio-blk-pci,drive=osdisk,bootindex=1",args)
        self.assertIn("virtio-blk-pci,drive=seed",args)
        self.assertNotIn("-boot",args)
        self.assertEqual(host.SERIAL,guest.SERIAL)
        self.assertEqual(host.SERIAL,"ProductBrain-B1-Suspend-Guest ds=nocloud")
        self.assertIn("type=1,serial="+host.SERIAL,args)
        self.assertNotIn("seedfrom",host.SERIAL)
        self.assertIn("seed_applied",host.BOOT_MARKERS)
        self.assertEqual(args.count("-chardev"),2)
        self.assertIn("isa-debugcon,iobase=0x402,chardev=firmware",args)
        self.assertIn("none",args[args.index("-nic")+1:args.index("-nic")+2])
        mock=Mock()
        mock.recv.side_effect=[b"private-canary Booting from Hard ",b"Disk",b""]
        trace=host.BootTrace(mock,host.FIRMWARE_MARKERS);trace.reader.join(2)
        flags=trace.flags()
        self.assertTrue(flags["hard_disk"]);self.assertFalse(flags["boot_handoff"])
        self.assertTrue(all(type(value) is bool for value in flags.values()))
        self.assertNotIn("private-canary",str(flags))
        mock.send.assert_not_called();mock.sendall.assert_not_called()
        trace.close()

    def test_offline_wait_is_guest_only_with_identity_and_no_nic_guard(self):
        script=host.OFFLINE_BOOTCMD
        self.assertLess(script.index('id -u'),script.index('mask systemd-networkd-wait-online.service'))
        self.assertLess(script.index(host.SERIAL),script.index('mask systemd-networkd-wait-online.service'))
        self.assertLess(script.index('ls -1 /sys/class/net'),script.index('mask systemd-networkd-wait-online.service'))
        self.assertEqual(script.count('mask systemd-networkd-wait-online.service'),1)
        self.assertIn('systemctl --no-block stop systemd-networkd-wait-online.service',script)
        self.assertNotIn('mask cloud-final',script)
        self.assertIn('unit_120_6_activating',host.BOOT_MARKERS)

    def test_cycle_diagnostics_are_phase_specific_bounded_and_redacted(self):
        self.assertEqual(host.SLEEP_PHASES,guest.SLEEP_PHASES)
        self.assertEqual(host.SLEEP_STAGES,guest.SLEEP_STAGES)
        sock=Mock()
        sock.recv.side_effect=[b"private-canary PB_B1_BOOT CYCLE_CALIBRATION_SIGNAL_",b"SLEEP\nPB_B1_BOOT CYCLE_FIXTURE_ERROR_IN_PROGRESS\n",b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        flags=trace.flags()
        self.assertTrue(flags['cycle_calibration_signal_sleep'])
        self.assertFalse(flags['cycle_fixture_signal_sleep'])
        self.assertTrue(flags['cycle_fixture_error_in_progress'])
        self.assertNotIn('private-canary',str(flags))
        trace.close()
        error=Mock();error.get_dbus_name.return_value='private-canary'
        self.assertEqual(guest.sleep_error(error),'error_other')
        error.get_dbus_name.return_value='org.freedesktop.login1.OperationInProgress'
        self.assertEqual(guest.sleep_error(error),'error_in_progress')
        with self.assertRaises(RuntimeError):guest.sleep_diagnostic('arbitrary','reply')
        with self.assertRaises(RuntimeError):guest.sleep_diagnostic('fixture','private-canary')

    def test_qmp_failure_stays_failed_even_with_pending_serial_record(self):
        qmp=Mock();qmp.cycle.side_effect=TimeoutError('original failure')
        serial=Mock();serial.items=queue.Queue()
        serial.items.put(('failed',{'stage':'fixture'}))
        with patch('builtins.print') as output:
            with self.assertRaisesRegex(TimeoutError,'original failure'):
                host.require_cycle(qmp,serial,70)
            flags=json.loads(output.call_args.args[0])['qmp_cycle_failure_diagnostic_only']
        self.assertTrue(flags['fixture_failed']);self.assertFalse(flags['calibration_failed'])
        self.assertEqual(host.serial_failure_flags(serial),{'record_pending':False})
        serial.items.put(('fixture_pass',{'untrusted':'private-canary'}))
        self.assertNotIn('private-canary',str(host.serial_failure_flags(serial)))
        qmp.cycle.assert_called_once_with(70)

    def test_transient_fixture_boot_command_is_guarded_and_one_shot(self):
        digest="a"*64
        cmd=host.fixture_bootcmd(digest)
        for guard in ("id -u",host.SERIAL,"ls -1 /sys/class/net","mkdir -m 700 /run/pb-suspend-fixture-once"):
            self.assertLess(cmd.index(guard),cmd.index("systemd-run"))
        self.assertIn("--no-block --unit=pb-suspend-fixture",cmd)
        self.assertIn("After=cloud-config.service systemd-logind.service dbus.service",cmd)
        self.assertIn("Requires=cloud-config.service systemd-logind.service dbus.service",cmd)
        self.assertIn("--property=Restart=no",cmd)
        self.assertIn("/run/pb-suspend-preview/guest.py "+digest,cmd)
        self.assertEqual(cmd.count("/run/pb-suspend-preview/guest.py"),1)
        self.assertNotIn('"runcmd":',(ROOT/"scripts/b1_guest_suspend/host.py").read_text())
        self.assertIn("fixture_unit_queued",host.BOOT_MARKERS)
        self.assertIn("payload_verified",host.BOOT_MARKERS)
        with self.assertRaises(RuntimeError):host.fixture_bootcmd("bad; command")

    def test_guest_manifest_requires_exact_bounded_files(self):
        with TemporaryDirectory() as name:
            root=Path(name);(root/"engine/python").mkdir(parents=True)
            rows=[]
            for relative in ("guest.py","engine/python/local_jobs.py"):
                path=root/relative;path.write_bytes(b"# exact disposable fixture\n");path.chmod(0o644)
                rows.append([relative,hashlib.sha256(path.read_bytes()).hexdigest()])
            manifest=root/"manifest.json"
            def write(rows):
                raw=json.dumps(rows,separators=(",",":")).encode("ascii");manifest.write_bytes(raw);manifest.chmod(0o644)
                return hashlib.sha256(raw).hexdigest()
            digest=write(rows);guest.verify_payload(root,digest)
            with self.assertRaises(RuntimeError):guest.verify_payload(root,"f"*64)
            extra=root/"untracked.py";extra.write_bytes(b"unexpected")
            with self.assertRaises(RuntimeError):guest.verify_payload(root,digest)
            extra.unlink()
            self.assertRaises(RuntimeError,guest.verify_payload,root,write(rows+rows[:1]))
            digest=write(rows)
            (root/"guest.py").write_bytes(b"changed")
            with self.assertRaises(RuntimeError):guest.verify_payload(root,digest)

    def test_full_stock_source_and_media_payload_agree_with_actual_guest_admission(self):
        flags={name:'1' for name in ('PB_B1_BROKER_CONTROL','PB_B1_TRACEFS_CONTROL','PB_B1_FD_CAUSALITY_CONTROL','PB_B1_DEFERRED_CONTROL','PB_B1_STOCK_ACTUATOR')}
        with patch.dict(os.environ,flags,clear=True),TemporaryDirectory() as name:
            root=Path(name);rows=[]
            paths=host.source_paths(media={'diagnostic_only':True})
            for source in paths:
                relative=source if source.startswith(('engine/','tests/')) else Path(source).name
                raw=host.git('show','HEAD:'+source);file=root/relative;file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(raw);file.chmod(0o644)
                rows.append([relative,hashlib.sha256(raw).hexdigest()])
            self.assertTrue({'protected_stock_actuator.py','protected_recipient_service.py','protected_recipient_root.py','protected_recipient_isolation.py','protected_recipient_terminal.py','protected_startup_media_guest.py'}<=set(row[0] for row in rows))
            def seal():
                raw=json.dumps(rows,separators=(',',':')).encode('ascii');file=root/'manifest.json';file.write_bytes(raw);file.chmod(0o644);return hashlib.sha256(raw).hexdigest()
            guest.verify_payload(root,seal())
            unknown=root/'protected_unreviewed.py';unknown.write_bytes(b'x');unknown.chmod(0o644);rows.append([unknown.name,hashlib.sha256(b'x').hexdigest()])
            with self.assertRaises(RuntimeError):guest.verify_payload(root,seal())

    def test_combined_cycle_two_strict_records_one_suspend_and_identity(self):
        identity="a"*64
        ready={"cycle_id":identity,"sleep_signal_subscribed":True,"delay_inhibitor":True}
        cal={k:True for k in host.PHASES["calibration_pass"]}
        cal.update(cycle_id=identity,suspend_ms=70000,kernel_success_delta=1)
        fixture={k:True for k in host.PHASES["fixture_pass"]};fixture.update(cal)
        complete={"cycle_id":identity,"cleanup_complete":True}
        records=[("calibration_ready",ready),("fixture_ready",ready),("calibration_pass",cal),
                 ("fixture_pass",fixture),("fixture_complete",complete)]
        def serial(rows):
            return host.Serial(io.BytesIO(b"".join(b"PB_GUEST_SUSPEND "+json.dumps({"phase":phase,**body}).encode()+b"\n" for phase,body in rows)))
        with patch.dict(os.environ,{"GITHUB_SHA":"exact-disposable-test"}),patch("builtins.print") as output:
            qmp=Mock();wire=serial(records)
            self.assertEqual(host.combined_cycle(qmp,wire,"image","source"),(cal,fixture));wire.finish(1)
            qmp.cycle.assert_called_once_with(70)
            self.assertEqual(json.loads(output.call_args.args[0])["qualification"],"real_guest_S3_combined_cycle_calibration_only")
            for altered in (
                [records[0],("fixture_ready",{**ready,"cycle_id":"b"*64}),*records[2:]],
                [records[0],records[0],*records[2:]],
                [records[0],records[2],*records[3:]],
            ):
                qmp=Mock()
                with self.assertRaises(RuntimeError):host.combined_cycle(qmp,serial(altered),"image","source")
                qmp.cycle.assert_not_called()
            for altered in (
                [*records[:2],("calibration_pass",{**cal,"cycle_id":"b"*64}),*records[3:]],
                [*records[:3],("fixture_pass",{**fixture,"suspend_ms":71000}),records[4]],
                [*records[:3],records[2],records[4]],
                [*records[:4],("fixture_complete",{**complete,"cycle_id":"b"*64})],
                [*records[:3],("fixture_pass",{k:v for k,v in fixture.items() if k!="journals_unchanged"}),records[4]],
            ):
                qmp=Mock()
                with self.assertRaises(RuntimeError):host.combined_cycle(qmp,serial(altered),"image","source")
                qmp.cycle.assert_called_once_with(70)
        with self.assertRaises(RuntimeError):host.parse_record(b"PB_GUEST_SUSPEND "+json.dumps({"phase":"calibration_pass",**cal,"suspend_ms":6000}).encode())

    def test_fixed_qmp_allowlist_denies_before_any_socket(self):
        client=object.__new__(host.QMP)
        for method in ('stop','cont','system_reset','system_powerdown','human-monitor-command','quit'):
            with self.assertRaisesRegex(RuntimeError,'QMP method denied'):client.execute(method)
    def test_imported_guest_rejects_wrong_identity_without_emitting_or_sleep(self):
        for identity in ("not-designated","ProductBrain-B1-Suspend-Guest",host.SERIAL+";s=https://invalid.example"):
            with patch.object(guest,"text",return_value=identity),patch.object(guest,"emit") as emit,patch.object(guest,"sleep_cycle") as cycle:
                with self.assertRaisesRegex(RuntimeError,"not designated guest"):guest.main()
                emit.assert_not_called();cycle.assert_not_called()
    def test_preview_job_branch_and_bounds(self):
        s=(ROOT/'.github/workflows/b1-guest-suspend-preview.yml').read_text()
        for token in ("github.event.pull_request.draft == true", "github.event.pull_request.head.repo.full_name == github.repository", "github.base_ref == 'develop'", "github.head_ref == 'feat/ordinary-product-understanding'",'timeout-minutes: 28','timeout-minutes: 2','timeout-minutes: 19','persist-credentials: false'):
            self.assertIn(token,s)
        self.assertNotIn('push:',s)
        self.assertEqual(host.HEAD_BRANCH,'feat/ordinary-product-understanding')
    def test_tracefs_projection_is_fixed_loss_and_category_contract(self):
        categories={name for _,name in module("tracefs_calibration").EVENTS}
        loss={"overrun":0,"commit overrun":0,"dropped events":0}
        row={"state":"observed_calibration","event_ids":{name:i+1 for i,name in enumerate(sorted(categories))},
             "positive_counts":{name:4 for name in categories},"positive_loss":loss,
             "overflow_counts":{name:2 for name in categories},"overflow_loss":{**loss,"overrun":100},
             "overflow_observation":"held_due_to_loss","fd_object_causality_qualified":False,
             "stock_broker_causality_qualified":False}
        self.assertTrue(guest.valid_tracefs_projection(row))
        for bad in ({**row,"raw":"private"},
                    {**row,"positive_loss":{**loss,"dropped events":1}},
                    {**row,"overflow_loss":loss},
                    {**row,"overflow_counts":{**row["overflow_counts"],"sys_enter_openat":8192}},
                    {**row,"event_ids":{name:1 for name in categories}},
                    {**row,"positive_counts":{**row["positive_counts"],"sys_enter_read":True}},
                    {**row,"fd_object_causality_qualified":True}):
            self.assertFalse(guest.valid_tracefs_projection(bad))
        flags={"tracefs_control_held":False,"tracefs_control_pass":True,"capped":False,
               "read_error":False,"eof":False}
        trace=Mock()
        trace.flags.return_value=flags
        self.assertEqual(host.optional_tracefs_result(trace,.1),"synthetic_loss_calibration_observed")
        for bad in ({**flags,"tracefs_control_held":True},{**flags,"capped":True},
                    {**flags,"read_error":True},{**flags,"tracefs_control_pass":False,"eof":True}):
            trace.flags.return_value=bad
            self.assertEqual(host.optional_tracefs_result(trace,.1),"held")

    def test_tracefs_held_shape_and_exact_terminal_stage(self):
        import json
        held={"state":"held","stage":"mount_guard","fd_object_causality_qualified":False,
              "stock_broker_causality_qualified":False}
        self.assertEqual(guest.tracefs_result_projection(json.dumps(held).encode(),0,host.TRACEFS_STAGES),(False,"mount_guard"))
        self.assertEqual(guest.tracefs_result_projection(json.dumps({**held,"stage":"private value"}).encode(),0,host.TRACEFS_STAGES),(False,"unknown"))
        self.assertEqual(guest.tracefs_result_projection(b'{"state":"held","stage":"mount_guard","stage":"root_guard"}',0,host.TRACEFS_STAGES),(False,"unknown"))
        trace=Mock();trace.flags.return_value={"capped":False,"read_error":False,"tracefs_control_pass":False,
                                              "tracefs_control_held":True,"tracefs_stage_mount_guard":True}
        self.assertEqual(host.tracefs_failure_detail(trace),{"stage":"mount_guard"})
        trace.flags.return_value={**trace.flags.return_value,"tracefs_stage_root_guard":True}
        self.assertEqual(host.tracefs_failure_detail(trace),{"stage":"unknown"})
        self.assertIn(b"PB_B1_BOOT TRACEFS_CONTROL_HELD_STAGE_MOUNT_GUARD",host.BOOT_MARKERS.values())
        sock=Mock();sock.recv.side_effect=[b"PB_B1_BOOT TRACEFS_CONTROL_HELD_STAGE_MOUNT_GUARD\r",b"\n",
                                          b"private-canary PB_B1_BOOT TRACEFS_CONTROL_HELD\n",b"PB_B1_BOOT TRACEFS_CONTROL_HELD",b""]
        partial=host.BootTrace(sock);partial.reader.join(2)
        self.assertTrue(partial.flags()["tracefs_stage_mount_guard"])
        self.assertFalse(partial.flags()["tracefs_control_held"])
        self.assertEqual(host.tracefs_failure_detail(partial),{"stage":"unknown"})
        sock=Mock();sock.recv.side_effect=[b"PB_B1_BOOT TRACEFS_CONTROL_HELD_STAGE_MOUNT_GUARD\n",
                                          b"PB_B1_BOOT TRACEFS_CONTROL_HELD\r",b"\n",b""]
        complete=host.BootTrace(sock);complete.reader.join(2)
        self.assertTrue(complete.flags()["tracefs_control_held"])
        self.assertEqual(host.tracefs_failure_detail(complete),{"stage":"mount_guard"})

    def test_tracefs_optional_only_after_complete_and_never_packaged(self):
        guest_source=(ROOT/"scripts/b1_guest_suspend/guest.py").read_text()
        host_source=(ROOT/"scripts/b1_guest_suspend/host.py").read_text()
        self.assertLess(guest_source.index('emit("fixture_complete"'),guest_source.index('if len(args)==1:\n        trace_ok=optional_tracefs_control()'))
        self.assertIn('optional_fd_causality(broker_ok is True and trace_ok is True)',guest_source)
        self.assertIn('if packaged_hash is None and os.environ.get("PB_B1_TRACEFS_CONTROL")=="1":',host_source)
        self.assertIn('if packaged is None and os.environ.get("PB_B1_TRACEFS_CONTROL")=="1":',host_source)
        self.assertLess(host_source.index('result=combined_cycle(qmp,serial'),host_source.index('tracefs_control=optional_tracefs_result'))
        self.assertNotIn("tracefs",str(host.PHASES))

    def test_disposable_selected_source_real_queue_no_fetch_revocation(self):
        with TemporaryDirectory() as name:
            owner,key,_=guest.selected_source(Path(name))
            queued=owner('read_local_connector',{})
            self.assertEqual(queued.get('state'),'queued');self.assertEqual(queued.get('fetch_attempts'),0)
            revoked=owner('revoke_local_connector',key)
            self.assertEqual(revoked.get('fetch_attempts'),0)
            after=owner('run_local_connector',key)
            self.assertNotEqual(after.get('state'),'active');self.assertEqual(after.get('fetch_attempts'),0)



class HostExecutableEntrypointTests(unittest.TestCase):
    def test_cli_denies_invalid_command_and_unreviewed_preflight_before_guest_work(self):
        import sys
        from pathlib import Path
        import subprocess
        script=Path(__file__).resolve().parents[1]/"scripts/b1_guest_suspend/host.py"
        for args,reason in (([],"not hosted runner"),(["not-a-supported-command"],"unexpected guest command"),(["--ordinary-admission-only"],"not hosted runner")):
            result=subprocess.run([sys.executable,str(script),*args],env={"PATH":os.defpath,"LANG":"C"},capture_output=True,text=True,timeout=5)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(reason,result.stderr)
            self.assertNotIn("NameError",result.stderr)


    def test_fixed_boot_phase_timing_no_raw_content_or_progress_authority(self):
        import json,time
        sock=Mock()
        sock.recv.side_effect=[b"private-path /private/canary PB_B1_BOOT SEED_APPLIED\n",
            b"PB_B1_BOOT OFFLINE_WAIT_MASKED\nPB_B1_BOOT UNIT_30_0_inactive\n",
            b"".join(f"PB_B1_BOOT UNIT_30_{i}_inactive\n".encode() for i in range(1,len(host.GUEST_UNITS))),
            b"PB_B1_BOOT SEED_APPLIED\n",b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        row=trace.boot_timing()
        self.assertEqual(set(row),{"seed_applied","offline_wait_masked","unit_30_started","unit_30_complete"})
        self.assertLessEqual(row["seed_applied"],row["unit_30_complete"])
        self.assertLessEqual(row["unit_30_started"],row["unit_30_complete"])
        self.assertNotIn("private",json.dumps(row))
        self.assertTrue(all(type(v)is float and 0<=v<=600 for v in row.values()))
        self.assertFalse(trace.recent_packaged_progress())
        self.assertFalse(trace.recent_source_progress())
        with trace.lock:
            original=trace.boot_first["seed_applied"]
            trace.boot_first["unapproved_raw_path"]=time.monotonic()
            trace._observe_boot_timing()
            self.assertEqual(trace.boot_first["seed_applied"],original)
        self.assertNotIn("unapproved_raw_path",trace.boot_timing())
        trace.close()


    def test_stock_mount_projection_strict_single_terminal_diagnostic(self):
        import json
        row=[["a"*64,"run","tmpfs","ro","unknown"]]
        line=host.MOUNT_DIAG_PREFIX+json.dumps(row,separators=(',',':')).encode()+b"\n"
        for chunks,expected in (([line[:30],line[30:]],row),([line,line],None),
                                ([host.MOUNT_DIAG_PREFIX+b'["raw-private"]\n'],None),
                                ([b"prefix"+line],None)):
            sock=Mock();sock.recv.side_effect=[*chunks,b""]
            trace=host.BootTrace(sock);trace.reader.join(2)
            self.assertEqual(trace.stock_mount_snapshot(),expected)
            trace.close()


    def test_source_boot_extension_requires_exact_rev7_milestones(self):
        sock=Mock();sock.recv.side_effect=[b""]
        trace=host.BootTrace(sock);trace.reader.join(2)
        actual={"kernel":6.394,"init_local":64.944,"seed_applied":181.748,
                "offline_wait_masked":185.817,"fixture_unit_queued":186.302,
                "unit_30_started":216.084,"unit_30_complete":217.749,"init_stage":237.923}
        with trace.lock:trace.eof=False;trace.boot_first=dict(actual)
        with patch.object(host.time,"monotonic",return_value=300):
            self.assertTrue(trace.recent_source_boot_progress())
            with trace.lock:trace.boot_first.pop("init_stage")
            self.assertFalse(trace.recent_source_boot_progress())
            with trace.lock:trace.boot_first={**actual,"init_stage":170}
            self.assertFalse(trace.recent_source_boot_progress())
            with trace.lock:trace.boot_first=dict(actual);trace.seen["cloud_error"]=True
            self.assertFalse(trace.recent_source_boot_progress())
            with trace.lock:trace.seen["cloud_error"]=False
        with patch.object(host.time,"monotonic",return_value=314):
            self.assertFalse(trace.recent_source_boot_progress())
        trace.close()

    def test_source_boot_allowance_is_bounded_and_never_packaged_or_repeated(self):
        import queue
        for remaining,status,recent,packaged,wanted in ((820,"running",True,None,120),
                (800,"running",True,None,100),(714,"running",True,None,None),
                (900,"paused",True,None,None),(900,"running",False,None,None),
                (900,"running",True,{},None)):
            trace=Mock();trace.recent_source_progress.return_value=False
            trace.recent_source_boot_progress.return_value=recent
            qmp=Mock();qmp.execute.return_value={"status":status}
            serial=Mock();serial.expect.side_effect=[queue.Empty(),queue.Empty()]
            with patch.object(host.time,"monotonic",return_value=300):
                with self.assertRaisesRegex(RuntimeError,"record absent"):
                    host.calibration_ready(qmp,serial,packaged,trace,source_deadline=remaining)
            calls=[x.args for x in serial.expect.call_args_list]
            self.assertEqual(calls,[("calibration_ready",300)]+([] if wanted is None else [("calibration_ready",wanted)]))
        # Existing policy-progress allowance wins and cannot chain a new
        # boot-progress extension after its own timeout.
        trace=Mock();trace.recent_source_progress.return_value=True
        trace.recent_source_boot_progress.return_value=True
        qmp=Mock();qmp.execute.return_value={"status":"running"}
        serial=Mock();serial.expect.side_effect=[queue.Empty(),queue.Empty()]
        with patch.object(host.time,"monotonic",return_value=300):
            with self.assertRaises(RuntimeError):host.calibration_ready(qmp,serial,None,trace,source_deadline=900)
        self.assertEqual([x.args for x in serial.expect.call_args_list],[("calibration_ready",300),("calibration_ready",60)])

if __name__=='__main__':unittest.main()
