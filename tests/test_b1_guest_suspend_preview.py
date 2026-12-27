"""Source checks only; never boot a guest, acquire an image or use host sleep."""
import importlib.util
import io
import json
import queue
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
        record.update(suspend_ms=70000,kernel_success_delta=1)
        wire=lambda row:b'PB_GUEST_SUSPEND '+json.dumps(row).encode()
        self.assertEqual(host.parse_record(wire(record))[0],phase)
        for modified in ({**record,'suspend_ms':0},{**record,'one_effect_per_job':False},{**record,'untrusted':'no'},
                         {k:v for k,v in record.items() if k!='journals_unchanged'}):
            with self.assertRaises(RuntimeError):host.parse_record(wire(modified))
        with self.assertRaises(RuntimeError):host.parse_record(b'PB_GUEST_SUSPEND {"phase":"fixture_pass","phase":"fixture_ready"}')
        self.assertEqual(host.parse_record(wire({'phase':'failed','stage':'calibration'})),('failed',{'stage':'calibration'}))
        with self.assertRaises(RuntimeError):host.parse_record(wire({'phase':'failed','stage':'arbitrary'}))
    def test_terminal_cleanup_requires_explicit_completion_and_exact_eof(self):
        complete=b'PB_GUEST_SUSPEND {"phase":"fixture_complete","cleanup_complete":true}\n'
        serial=host.Serial(io.BytesIO(complete));self.assertEqual(serial.expect('fixture_complete',1),{'cleanup_complete':True});serial.finish(1)
        for extra in (b'unexpected text\n',complete,b'PB_GUEST_SUSPEND {"phase":"failed","stage":"fixture"}\n'):
            serial=host.Serial(io.BytesIO(complete+extra));serial.expect('fixture_complete',1)
            with self.assertRaises(RuntimeError):serial.finish(1)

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
        for token in ("github.event.pull_request.draft == true", "github.event.pull_request.head.repo.full_name == github.repository", "github.base_ref == 'develop'", "github.head_ref == 'feat/ordinary-product-understanding'",'timeout-minutes: 25','persist-credentials: false'):
            self.assertIn(token,s)
        self.assertNotIn('push:',s)
        self.assertEqual(host.HEAD_BRANCH,'feat/ordinary-product-understanding')
    def test_disposable_selected_source_real_queue_no_fetch_revocation(self):
        with TemporaryDirectory() as name:
            owner,key,_=guest.selected_source(Path(name))
            queued=owner('read_local_connector',{})
            self.assertEqual(queued.get('state'),'queued');self.assertEqual(queued.get('fetch_attempts'),0)
            revoked=owner('revoke_local_connector',key)
            self.assertEqual(revoked.get('fetch_attempts'),0)
            after=owner('run_local_connector',key)
            self.assertNotEqual(after.get('state'),'active');self.assertEqual(after.get('fetch_attempts'),0)

if __name__=='__main__':unittest.main()
