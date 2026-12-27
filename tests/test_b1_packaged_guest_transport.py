"""Source and synthetic tar/serial protocol guards, never mounts or boots."""
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts/b1_guest_suspend'/f'{name}.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
transport=module('packaged_transport');guest=module('packaged_guest');host=module('host')


class PackagedGuestTransport(unittest.TestCase):
    def _tar(self,path,kind='valid'):
        with tarfile.open(path,'w') as archive:
            data=b'private exact synthetic executable'
            info=tarfile.TarInfo('./usr/lib/ProductBrain/engine/productbrain-engine');info.mode=0o755;info.size=len(data)
            if kind=='symlink':info.type=tarfile.SYMTYPE;info.linkname='/outside';info.size=0
            if kind=='traversal':info.name='../engine/productbrain-engine'
            archive.addfile(info,io.BytesIO(data))
            if kind=='duplicate':archive.addfile(info,io.BytesIO(data))
        return data

    def test_only_exact_regular_engine_member_is_copied(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            for kind in ('valid','symlink','duplicate','traversal'):
                archive=root/f'{kind}.tar';dest=root/f'{kind}.engine';data=self._tar(archive,kind)
                if kind=='valid':
                    self.assertEqual(transport.extract_engine(archive,dest),(hashlib.sha256(data).hexdigest(),len(data)))
                    self.assertEqual(dest.read_bytes(),data)
                else:
                    with self.assertRaises(RuntimeError):transport.extract_engine(archive,dest)
                    self.assertFalse(dest.exists())

    def test_unreviewed_source_gate_never_touches_package_or_host(self):
        self.assertEqual(transport.REVIEWED_SOURCE_PROOF, {"source_head":"6a9d429ebf8699477213ab4d1796a44f2bc6bd7f","preview":"6ce8b2de54cf203513f0442954aeb35ec9caee99","tree":"a4ec2b38410eba2e285e90e56cc5a266230b8283","job":160896400928})
        with patch.object(transport,"REVIEWED_SOURCE_PROOF",None),patch.object(transport.subprocess,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'pending reviewed real source S3'):
                transport.create_transport(Path('/not-real'),Path('/not-real'),'a'*40,'b'*40)
            run.assert_not_called()

    def test_manifest_is_exact_and_default_no_iso(self):
        data={'candidate':'a'*40,'tree':'b'*40,'package_sha256':'c'*64,'engine_sha256':'d'*64,
              'engine_size':123,'package':'product-brain','version':'0.0.3','architecture':'amd64'}
        raw=json.dumps(data).encode();identity=hashlib.sha256(raw).hexdigest()
        self.assertEqual(guest.manifest(raw,identity),data)
        for bad in ({**data,'version':'0.0.2'},{**data,'engine_size':True},{**data,'extra':'x'}):
            raw=json.dumps(bad).encode()
            with self.assertRaises(RuntimeError):guest.manifest(raw,hashlib.sha256(raw).hexdigest())
        ordinary=host.qemu_args(Path('/tmp/private'))
        optional=host.qemu_args(Path('/tmp/private'),packaged=True)
        self.assertEqual(optional[:len(ordinary)],ordinary)
        self.assertEqual(optional[-4:],['-drive','file=/tmp/private/engine.iso,format=raw,if=none,id=packaged,readonly=on','-device','virtio-blk-pci,drive=packaged'])
        self.assertEqual(optional.count('virtio-blk-pci,drive=osdisk,bootindex=1'),1)
        self.assertIn('none',optional[optional.index('-nic')+1:optional.index('-nic')+2])
        self.assertEqual(host.fixture_bootcmd('e'*64).count('e'*64),1)
        self.assertEqual(host.fixture_bootcmd('e'*64,identity).count(identity),1)

    def test_independent_exact_sqlite_result_shape_refuses_replacement(self):
        raw=json.dumps({"case":"Guest comments","evidence":"fixture#text"},sort_keys=True,separators=(",",":"))
        digest=hashlib.sha256(raw.encode()).hexdigest()
        effect=json.dumps({"result":"Existing editors retain access"},sort_keys=True,separators=(",",":"))
        def outcome(job):return (job,digest,effect,hashlib.sha256((job+":"+digest+":"+effect).encode()).hexdigest())
        a,b='guest-commit-a','guest-expire-b'
        before=([(a,'done',1,None,digest),(b,'leased',1,123,digest)],[outcome(a)])
        done=([(a,'done',1,None,digest),(b,'done',2,None,digest)],[outcome(a),outcome(b)])
        guest.validate_snapshot(before,False);guest.validate_snapshot(done,True)
        for bad in ((done[0],[outcome(b),outcome(a)]),(done[0],[outcome(a),outcome(a)]),
                    ([(a,'done',1,None,digest),(b,'done',1,None,digest)],done[1])):
            with self.assertRaises(RuntimeError):guest.validate_snapshot(bad,True)

    def test_controller_held_projection_never_exposes_raw_payload(self):
        candidates=(
            ({"state":"held","stage":"run_noexec"},"PACKAGED_CONTROL_HELD_STAGE_RUN_NOEXEC"),
            ({"state":"held","stage":"private-canary"},"PACKAGED_WRAPPER_STAGE_START"),
            ({"state":"held","stage":"guard","extra":"private-canary"},"PACKAGED_WRAPPER_STAGE_START"),
            ({"state":"held","stage":[]},"PACKAGED_WRAPPER_STAGE_START"),
        )
        for row,expected in candidates:
            diag=Mock()
            with patch.object(guest,"line",return_value=row),self.assertRaisesRegex(RuntimeError,"controller held"):
                guest.controller_frame(None,60,"start",diag)
            diag.assert_called_once_with(expected)
        diag=Mock()
        with patch.object(guest,"line",side_effect=ValueError("private-canary")),self.assertRaisesRegex(RuntimeError,"frame held"):
            guest.controller_frame(None,60,"start",diag)
        diag.assert_called_once_with("PACKAGED_WRAPPER_STAGE_START")
        with patch.object(guest,"line",return_value={"state":"initialized"}):
            self.assertEqual(guest.controller_frame(None,60,"start",diag),{"state":"initialized"})

    def test_controller_exception_reports_only_fixed_stage(self):
        out=io.BytesIO()
        def fail(expected,stage):
            stage("unmarked_owner_boot")
            raise OSError("private-canary")
        with patch.object(guest,"controller",side_effect=fail),self.assertRaises(SystemExit) as caught:
            guest.run_controller("a"*64,out)
        self.assertEqual(caught.exception.code,1)
        self.assertEqual(json.loads(out.getvalue()),{"state":"held","stage":"unmarked_owner_boot"})
        self.assertNotIn(b"private-canary",out.getvalue())

    def test_packaged_boot_projection_requires_complete_fixed_lines(self):
        sock=Mock()
        sock.recv.side_effect=[b"unknown PB_B1_BOOT PACKAGED_FIXTURE_STAGE_INITIALIZED\n",
                               b"PB_B1_BOOT PACKAGED_FIXTURE_STAGE_START\r",b"\n",
                               b"PB_B1_BOOT PACKAGED_CONTROL_HELD_STAGE_RUN_NOEXEC_SUFFIX\n",
                               b"PB_B1_BOOT PACKAGED_CONTROL_HELD_STAGE_RUN_NOEXEC\n",
                               b"PB_B1_BOOT PACKAGED_WRAPPER_STAGE_START",b""]
        trace=host.BootTrace(sock);trace.reader.join(2);flags=trace.flags()
        self.assertTrue(flags["packaged_fixture_start"]);self.assertTrue(flags["packaged_control_run_noexec"])
        self.assertFalse(flags["packaged_fixture_initialized"]);self.assertFalse(flags["packaged_wrapper_start"])
        self.assertNotIn("unknown PB",str(flags));trace.close()

    def test_guest_exec_mount_is_separate_from_private_workspace(self):
        self.assertEqual(guest.ROOT,Path("/run/pb-suspend-packaged"))
        self.assertEqual(guest.EXEC_ROOT,Path("/opt/pb-suspend-packaged-exec"))
        self.assertEqual(guest.ENGINE,guest.EXEC_ROOT/"productbrain-engine")
        self.assertEqual(guest.EXEC_TMP,guest.EXEC_ROOT/"tmp")
        # No guest mount or process required: exercise exact statvfs admission.
        with patch.object(guest.os,"statvfs",return_value=Mock(f_flag=os.ST_NOEXEC)):
            self.assertFalse(guest.executable_mount(guest.ENGINE))
        with patch.object(guest.os,"statvfs",return_value=Mock(f_flag=0)):
            self.assertTrue(guest.executable_mount(guest.ENGINE))
        src=(ROOT/"scripts/b1_guest_suspend/packaged_guest.py").read_text()
        self.assertEqual(src.count("with owner(engine,workspace,runtime,home,temp=EXEC_TMP)"),3)
        self.assertEqual(src.count('"TMPDIR":str(EXEC_TMP)'),2)
        self.assertIn('os.chown(engine,0,0);engine.chmod(0o555)',src)
        self.assertIn('EXEC_ROOT.mkdir(mode=0o755)',src)
        self.assertNotIn('remount,exec',src)

    def test_exact_executable_identity_and_mount_refusal(self):
        with TemporaryDirectory() as name:
            root=Path(name);engine=root/"engine";raw=b"synthetic verified engine"
            engine.write_bytes(raw);engine.chmod(0o555)
            temp=root/"tmp";temp.mkdir(mode=0o700)
            evidence={"engine_size":len(raw),"engine_sha256":hashlib.sha256(raw).hexdigest()}
            real_lstat=Path.lstat
            def fake_lstat(path):
                info=real_lstat(path)
                if path==engine:
                    return Mock(st_mode=info.st_mode,st_uid=0,st_nlink=info.st_nlink,st_size=info.st_size)
                return info
            stage=Mock()
            with patch.object(guest,"ENGINE",engine),patch.object(guest,"EXEC_ROOT",root),patch.object(guest,"EXEC_TMP",temp),patch.object(guest,"exact_directory"),patch.object(Path,"lstat",fake_lstat),patch.object(guest,"executable_mount",return_value=True):
                self.assertEqual(guest.executable_identity(evidence,stage),engine)
                stage.assert_not_called()
                with patch.object(guest,"executable_mount",side_effect=[True,False]):
                    with self.assertRaisesRegex(RuntimeError,"execution mount unavailable"):
                        guest.executable_identity(evidence,stage)
                    stage.assert_called_once_with("run_noexec")
                with self.assertRaisesRegex(RuntimeError,"executable identity"):
                    guest.executable_identity({**evidence,"engine_sha256":"0"*64},stage)

    def test_exec_cleanup_refuses_replaced_root(self):
        with patch.object(guest,"executable_parent"),patch.object(guest,"exact_directory",return_value=Mock(st_dev=7,st_ino=9)),patch.object(guest.shutil,"rmtree") as remove:
            with self.assertRaisesRegex(RuntimeError,"root replaced"):
                guest.remove_executable_tree((7,8))
            remove.assert_not_called()
            guest.remove_executable_tree((7,9))
            remove.assert_called_once_with(guest.EXEC_ROOT)

    def test_failed_controller_does_not_remove_runtime_or_executable(self):
        instance=guest.PackagedGuest.__new__(guest.PackagedGuest)
        instance.process=Mock(returncode=1)
        instance.process.poll.return_value=1
        with patch.object(guest.shutil,"rmtree") as remove,patch.object(guest,"remove_executable_tree") as exe:
            with self.assertRaisesRegex(RuntimeError,"controller cleanup held"):instance.close()
            remove.assert_not_called();exe.assert_not_called()

    def test_partial_child_frame_has_bounded_deadline(self):
        read,write=os.pipe()
        try:
            with os.fdopen(read,'rb') as stream:
                os.write(write,b'{')
                with self.assertRaisesRegex(RuntimeError,'timeout'):guest.line(stream,.02)
        finally:os.close(write)

    def test_optional_workflow_runs_only_after_mandatory_and_holds_budget(self):
        workflow=(ROOT/'.github/workflows/desktop-linux.yml').read_text()
        mandatory=workflow.index('bash scripts/verify_desktop_linux.sh')
        optional=workflow.index('id: optional_packaged_guest')
        report=workflow.index('name: Report optional packaged guest outcome separately')
        self.assertLess(mandatory,optional);self.assertLess(optional,report)
        block=workflow[optional:report]
        for gate in ('!cancelled()',"steps.installed_verify.outcome == 'success'","steps.installed_verify.outputs.optional_artifact_ready == '1'",'github.event.pull_request.draft == true','github.event.pull_request.head.repo.full_name == github.repository','timeout-minutes: 15'):
            self.assertIn(gate,block)
        self.assertIn('timeout --kill-after=5s "${cap}s" bash scripts/b1_guest_suspend/run_packaged_preview.sh',block)
        self.assertIn('cap=$((64*60-(now-start)-255))',block)
        self.assertIn('if (( cap > 840 )); then cap=840; fi',block)
        self.assertIn('if (( cap < 600 )); then cap=600; fi',block)
        self.assertIn('timeout-minutes: 64',workflow)
        self.assertIn('B1_PACKAGED_GUEST_OPTIONAL_RESULT=held_failed_or_cancelled',workflow[report:])
        script=ROOT/'scripts/b1_guest_suspend/run_packaged_preview.sh'
        with TemporaryDirectory() as folder:
            root=Path(folder);event=root/'event.json';output=root/'output'
            event.write_text(json.dumps({'repository':{'private':False,'full_name':'MitulPM/ProductBrain'},
                'pull_request':{'draft':True,'base':{'ref':'develop'},'head':{'ref':'feat/ordinary-product-understanding','repo':{'full_name':'MitulPM/ProductBrain'}}}}))
            env={**os.environ,'GITHUB_ACTIONS':'true','RUNNER_ENVIRONMENT':'github-hosted','GITHUB_EVENT_NAME':'pull_request','GITHUB_REPOSITORY':'MitulPM/ProductBrain',
                 'GITHUB_SHA':'a'*40,'GITHUB_EVENT_PATH':str(event),'GITHUB_OUTPUT':str(output),'PB_NATIVE_JOB_START_SECONDS':'invalid'}
            # Exact budget-held path returns before Git/package/APT/QEMU. The
            # synthetic event has no usable package or runner artifact location.
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(output.read_text(),'state=held_budget\n')
            # Synthetic time and event only; unknown runtime/host proof is
            # unchanged. Exercise admission at precise monotonic boundaries.
            # Only the test-local cut for /proc/uptime returns this fixed value.
            now=10000
            fakebin=root/'bin';fakebin.mkdir();cut=fakebin/'cut'
            cut.write_text('#!/bin/sh\n[ "$3" = /proc/uptime ] || exit 1\nprintf "10000\\n"\n')
            cut.chmod(0o700)
            env['PATH']=str(fakebin)+os.pathsep+os.environ['PATH']
            for elapsed,cap in ((47*60+20,840),(48*60,999),(51*60,600)):
                output.unlink()
                env.update(PB_NATIVE_JOB_START_SECONDS=str(now-elapsed),PB_PACKAGED_GUEST_CAP_SECONDS=str(cap))
                result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(output.read_text(),'state=held_budget\n')
            # Reproduce the measured 47m20s case: the remaining proof window
            # is 745s, with 255s reserved; it passes admission, then fails at
            # the intentional missing exact Git/package admission (no network).
            output.unlink();env.update(PB_NATIVE_JOB_START_SECONDS=str(now-47*60-20),PB_PACKAGED_GUEST_CAP_SECONDS='740')
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0);self.assertFalse(output.exists())
            self.assertIn(b'admitted with 740 seconds',result.stdout)
            env['GITHUB_REPOSITORY']='foreign/repository'
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0);self.assertFalse(output.exists())

    def test_optional_serial_proof_cannot_substitute_or_mismatch(self):
        id='a'*64;ready={'cycle_id':id,'sleep_signal_subscribed':True,'delay_inhibitor':True}
        calibration={k:True for k in host.PHASES['calibration_pass']};calibration.update(cycle_id=id,suspend_ms=70000,kernel_success_delta=1)
        fixture={k:True for k in host.PHASES['fixture_pass']};fixture.update(calibration)
        packaged_ready={'cycle_id':id,'manifest_sha256':'b'*64,'engine_sha256':'c'*64}
        packaged_pass={**packaged_ready,**{k:True for k in host.PACKAGED_PASS_FIELDS}}
        complete={'cycle_id':id,'cleanup_complete':True}
        rows=[('calibration_ready',ready),('fixture_ready',ready),('packaged_ready',packaged_ready),('calibration_pass',calibration),('fixture_pass',fixture),('packaged_pass',packaged_pass),('fixture_complete',complete)]
        def stream(rows):return host.Serial(io.BytesIO(b''.join(b'PB_GUEST_SUSPEND '+json.dumps({'phase':p,**v}).encode()+b'\n' for p,v in rows)))
        artifact=({'engine_sha256':'c'*64},'b'*64)
        with patch.dict(os.environ,{'GITHUB_SHA':'disposable'}),patch('builtins.print'):
            qmp=Mock();wire=stream(rows)
            self.assertEqual(host.combined_cycle(qmp,wire,'image','source',artifact),(calibration,fixture,packaged_pass));wire.finish(1)
            qmp.cycle.assert_called_once_with(70)
            for modified in (rows[:2]+rows[3:],rows[:2]+[('packaged_ready',{**packaged_ready,'engine_sha256':'f'*64})]+rows[3:]):
                qmp=Mock()
                with self.assertRaises(RuntimeError):host.combined_cycle(qmp,stream(modified),'image','source',artifact)
                qmp.cycle.assert_not_called()
            qmp=Mock()
            with self.assertRaises(RuntimeError):host.combined_cycle(qmp,stream(rows[:5]+[('packaged_pass',{**packaged_pass,'same_owner':False})]+rows[6:]),'image','source',artifact)
            qmp.cycle.assert_called_once_with(70)
            # Source-only mode refuses any unexpected packaged frame.
            with self.assertRaises(RuntimeError):host.combined_cycle(Mock(),stream(rows),'image','source')
