"""Source and synthetic tar/serial protocol guards, never mounts or boots."""
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import subprocess
import sys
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
        self.assertEqual(transport.REVIEWED_SOURCE_PROOF, {"source_head":"820915660c371baa8ef04244a579c8326a377579","preview":"5298320e7d6254625255c7f2ee594ef321de41c4","tree":"6458e99f01622fb1bc7166ab09f051088183d8df","job":161056093911})
        with patch.object(transport,"REVIEWED_SOURCE_PROOF",None),patch.object(transport.subprocess,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'pending reviewed real source S3'):
                transport.create_transport(Path('/not-real'),Path('/not-real'),'a'*40,'b'*40)
            run.assert_not_called()

    def test_single_reviewed_source_identity_and_post_fetch_recheck(self):
        script=ROOT/"scripts/b1_guest_suspend/packaged_transport.py"
        output=subprocess.run([sys.executable,"-I",str(script),"--reviewed-source-identity"],capture_output=True,check=True).stdout.decode().split()
        self.assertEqual(output,list(transport.reviewed_source_identity()))
        wrapper=(script.parent/"run_packaged_preview.sh").read_text()
        self.assertIn("--reviewed-source-identity",wrapper)
        self.assertNotIn("6a9d429ebf8699477213ab4d1796a44f2bc6bd7f",wrapper)
        recheck=wrapper.rindex('git merge-base --is-ancestor "$reviewed" HEAD')
        self.assertGreater(recheck,wrapper.index("--ordinary-admission-only"))
        self.assertLess(recheck,wrapper.index("# Stock Ubuntu-only prerequisite acquisition"))

    def test_merged_anchor_requires_exact_independently_recorded_preview_tree(self):
        proof=transport.REVIEWED_SOURCE_PROOF
        row={"commit":"a"*40,"tree":proof["tree"],"reviewed_preview":proof["preview"],"actual_job":123}
        with patch.object(transport,"REVIEWED_MERGED_SOURCE_ANCHOR",row):
            self.assertEqual(transport.reviewed_source_identity(),(row["commit"],row["tree"]))
        for changes in ({"tree":"b"*40},{"reviewed_preview":"c"*40},{"actual_job":True},{"extra":1}):
            with patch.object(transport,"REVIEWED_MERGED_SOURCE_ANCHOR",{**row,**changes}):
                with self.assertRaises(RuntimeError):transport.reviewed_source_identity()
        # Even a well-formed anchor still uses the unchanged actual ancestry
        # and tree checks in create_transport and the pre-acquisition wrapper.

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
        self.assertIn('optional_guest_budget.py',block)
        self.assertIn('prerequisites) prep=1',block)
        self.assertIn('held) echo',block)
        self.assertIn('timeout-minutes: 64',workflow)
        self.assertIn('B1_PACKAGED_GUEST_OPTIONAL_RESULT=held_failed_or_cancelled',workflow[report:])
        script=ROOT/'scripts/b1_guest_suspend/run_packaged_preview.sh'
        with TemporaryDirectory() as folder:
            root=Path(folder);event=root/'event.json';output=root/'output'
            event.write_text(json.dumps({'repository':{'private':False,'full_name':'MitulPM/ProductBrain'},
                'pull_request':{'draft':True,'base':{'ref':'develop'},'head':{'ref':'feat/ordinary-product-understanding','repo':{'full_name':'MitulPM/ProductBrain'}}}}))
            env={**os.environ,'GITHUB_ACTIONS':'true','RUNNER_ENVIRONMENT':'github-hosted','GITHUB_EVENT_NAME':'pull_request','GITHUB_REPOSITORY':'MitulPM/ProductBrain',
                 'GITHUB_SHA':'a'*40,'GITHUB_EVENT_PATH':str(event),'GITHUB_OUTPUT':str(output),'PB_NATIVE_JOB_START_SECONDS':'invalid','PB_OPTIONAL_MANDATORY_OUTCOME':'failure'}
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
            # Success at 42 minutes cannot spend a 600s packaged cap; it
            # reserves the independent GUI and may only prepare stock tools.
            env.update(PB_OPTIONAL_MANDATORY_OUTCOME='success',PB_NATIVE_JOB_START_SECONDS=str(now-42*60),
                       PB_PACKAGED_GUEST_CAP_SECONDS='600',PB_PACKAGED_PREREQUISITES_ONLY='0')
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(output.read_text(),'state=held_budget\n')
            output.unlink();env.update(PB_PACKAGED_GUEST_CAP_SECONDS='180',PB_PACKAGED_PREREQUISITES_ONLY='1')
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0);self.assertFalse(output.exists())
            self.assertIn(b'admitted with 180 seconds',result.stdout)
            env['PB_OPTIONAL_MANDATORY_OUTCOME']='failure'
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0);self.assertFalse(output.exists())
            env['GITHUB_REPOSITORY']='foreign/repository'
            result=subprocess.run(['bash',str(script)],cwd=root,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0);self.assertFalse(output.exists())

    def test_ordinary_mode_requires_both_bound_phases_and_preserves_incumbent_proof(self):
        cycle='a'*64;ready={'cycle_id':cycle,'sleep_signal_subscribed':True,'delay_inhibitor':True}
        cal={k:True for k in host.PHASES['calibration_pass']};cal.update(cycle_id=cycle,suspend_ms=70000,kernel_success_delta=1)
        fixture={k:True for k in host.PHASES['fixture_pass']};fixture.update(cal)
        bound={'cycle_id':cycle,'manifest_sha256':'b'*64,'engine_sha256':'c'*64}
        pkg={**bound,**{k:True for k in host.PACKAGED_PASS_FIELDS}}
        ordinary_ready={**bound,**{k:True for k in host.ORDINARY_READY_FIELDS}}
        ordinary_pass={**bound,**{k:True for k in host.ORDINARY_PASS_FIELDS}}
        complete={'cycle_id':cycle,'cleanup_complete':True}
        prefix=[('calibration_ready',ready),('fixture_ready',ready),('packaged_ready',bound)]
        middle=[('calibration_pass',cal),('fixture_pass',fixture),('packaged_pass',pkg)]
        suffix=[('fixture_complete',complete)]
        def wire(rows):return host.Serial(io.BytesIO(b''.join(b'PB_GUEST_SUSPEND '+json.dumps({'phase':p,**v}).encode()+b'\n' for p,v in rows)))
        artifact=({'engine_sha256':'c'*64},'b'*64)
        with patch.dict(os.environ,{'GITHUB_SHA':'disposable'}),patch('builtins.print'):
            for start,end,state in ((('ordinary_ready',ordinary_ready),('ordinary_pass',ordinary_pass),'passed'),
                                    (('ordinary_ready_held',bound),('ordinary_held',bound),'held'),
                                    (('ordinary_ready',ordinary_ready),('ordinary_held',bound),'held')):
                serial=wire(prefix+[start]+middle+[end]+suffix);qmp=Mock()
                result=host.combined_cycle(qmp,serial,'image','source',artifact,ordinary=True);serial.finish(1)
                self.assertEqual(result[:3],(cal,fixture,pkg));self.assertEqual(result[3]['state'],state);qmp.cycle.assert_called_once_with(70)
            for rows in (prefix+middle+[('ordinary_pass',ordinary_pass)]+suffix,
                         prefix+[('ordinary_ready_held',bound)]+middle+[('ordinary_pass',ordinary_pass)]+suffix,
                         prefix+[('ordinary_ready',{**ordinary_ready,'cycle_id':'d'*64})]+middle+[('ordinary_pass',ordinary_pass)]+suffix,
                         prefix+[('ordinary_ready',ordinary_ready)]+middle+[('ordinary_pass',{**ordinary_pass,'same_owners':False})]+suffix,
                         prefix+[('ordinary_ready',ordinary_ready)]+middle+suffix):
                with self.assertRaises(RuntimeError):host.combined_cycle(Mock(),wire(rows),'image','source',artifact,ordinary=True)
        self.assertIn(' ordinary ',host.fixture_bootcmd('e'*64,'b'*64,True))
        with self.assertRaises(RuntimeError):host.fixture_bootcmd('e'*64,None,True)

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

    def test_ordinary_activation_refuses_missing_reviewed_packaged_proof(self):
        self.assertEqual(host.REVIEWED_ORDINARY_BASE_PROOF["job_id"],161056094434)
        with patch.object(host,"REVIEWED_ORDINARY_BASE_PROOF",None),patch.dict(os.environ,{"PB_B1_ORDINARY_SUSPEND_REVIEWED":"1","PB_B1_PACKAGED_SUSPEND_REVIEWED":"1"}),patch.object(host,"guard"),patch.object(host.tempfile,"TemporaryDirectory") as temp:
            with self.assertRaisesRegex(RuntimeError,"ordinary base packaged proof not reviewed"):host.main()
            temp.assert_not_called()
        src=(ROOT/"scripts/b1_guest_suspend/ordinary_packaged_guest.py").read_text()
        self.assertIn("with owner(engine,ws,runtime,home,temp=EXEC_TMP)",src)
        self.assertIn("'TMPDIR':str(EXEC_TMP)",src)
        self.assertEqual(src.count("executable_identity("),2)
        self.assertNotIn("ROOT/'productbrain-engine'",src)

    def test_reviewed_base_record_validates_exact_actual_shape_and_ancestry(self):
        # Invented exact protocol-shape data, not a genuine observed record.
        cycle='1'*64;base='2'*40;head='3'*40;preview='4'*40;tree='5'*40
        cal={k:True for k in host.PHASES["calibration_pass"]}
        cal.update(cycle_id=cycle,suspend_ms=69000,kernel_success_delta=1)
        fixture={**{k:True for k in host.PHASES["fixture_pass"]},**cal}
        source={"qualification":"real_guest_S3_combined_cycle_source_fixture_only","candidate":preview,
                "image_sha256":"6"*64,"source_manifest_sha256":"7"*64,"calibration":cal,"fixture":fixture}
        package={"candidate":preview,"tree":tree,"package_sha256":"8"*64,"engine_sha256":"9"*64,
                 "engine_size":100,"package":"product-brain","version":"0.0.3","architecture":"amd64"}
        manifest=hashlib.sha256(json.dumps(package,sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()
        proof={"cycle_id":cycle,"manifest_sha256":manifest,"engine_sha256":package["engine_sha256"],**{k:True for k in host.PACKAGED_PASS_FIELDS}}
        packaged={"qualification":"real_guest_S3_packaged_owner_fixture_only","candidate":preview,"package":package,"manifest_sha256":manifest,"proof":proof}
        record={"source_head":head,"base":base,"preview":preview,"tree":tree,"run_id":1,"job_id":2,
                "source":source,"packaged":packaged,"optional_terminal":"qualified_fixture_only","mandatory_outcome":"failure"}
        results=[f"{tree} {base} {head}\n".encode(),(tree+"\n").encode(),b""]
        with patch.object(host,"git",side_effect=results) as git:
            host.ordinary_base_admission(record)
            self.assertEqual(git.call_args_list[-1].args,("merge-base","--is-ancestor",head,"HEAD"))
        for invalid in (None,{**record,"optional_terminal":"held_not_run"},
                        {**record,"source":{**source,"fixture":{**fixture,"old_worker_same":False}}},
                        {**record,"packaged":{**packaged,"proof":{**proof,"cleanup_complete":False}}},
                        {**record,"packaged":{**packaged,"proof":{**proof,"cycle_id":"0"*64}}},
                        {**record,"packaged":{**packaged,"manifest_sha256":"f"*64}},
                        {**record,"job_id":True}):
            with patch.object(host,"git") as git,self.assertRaises(RuntimeError):host.ordinary_base_admission(invalid)
            git.assert_not_called()
        with patch.object(host,"git",return_value=b"wrong tree or parents"),self.assertRaisesRegex(RuntimeError,"preview tree or parents"):
            host.ordinary_base_admission(record)
        with patch.object(host,"git",side_effect=results[:2]+[subprocess.CalledProcessError(1,"git")]),self.assertRaises(subprocess.CalledProcessError):
            host.ordinary_base_admission(record)

    def test_wrapper_ordinary_result_projection_distinct_from_base(self):
        # Exercise only the actual wrapper's terminal parser with synthetic
        # rows, never its downloads, package extraction or guest launch.
        wrapper=(ROOT/"scripts/b1_guest_suspend/run_packaged_preview.sh").read_text()
        script=wrapper.split("python3 -I - \"$log\" <<'PY'\n",1)[1].split("\nPY\n",1)[0]
        candidate='a'*40;cycle='b'*64;manifest='c'*64;engine='d'*64
        package={"candidate":candidate,"engine_sha256":engine}
        ids={"cycle_id":cycle,"manifest_sha256":manifest,"engine_sha256":engine}
        source={"qualification":"real_guest_S3_combined_cycle_source_fixture_only","candidate":candidate,"fixture":{"cycle_id":cycle}}
        packaged={"qualification":"real_guest_S3_packaged_owner_fixture_only","candidate":candidate,"package":package,"manifest_sha256":manifest,"proof":{**ids,**{k:True for k in host.PACKAGED_PASS_FIELDS}}}
        ordinary={"qualification":"real_guest_S3_ordinary_packaged_build_finding_challenge","candidate":candidate,"package":package,"manifest_sha256":manifest,"state":"held","proof":ids}
        with TemporaryDirectory() as folder:
            root=Path(folder);log=root/'log';out=root/'output'
            def run(extra,requested):
                log.write_text("\n".join(json.dumps(row) for row in [source,packaged,*extra])+"\n")
                out.unlink(missing_ok=True)
                env={**os.environ,"GITHUB_SHA":candidate,"GITHUB_OUTPUT":str(out),"PB_B1_ORDINARY_SUSPEND_REVIEWED":"1" if requested else "0"}
                return subprocess.run([sys.executable,"-I","-",str(log)],input=script,text=True,capture_output=True,env=env)
            self.assertEqual(run([],False).returncode,0);self.assertFalse(out.exists())
            self.assertEqual(run([ordinary],True).returncode,0);self.assertEqual(out.read_text(),"ordinary_state=held\n")
            passed={**ordinary,"state":"passed","proof":{**ids,**{k:True for k in host.ORDINARY_PASS_FIELDS}}}
            self.assertEqual(run([passed],True).returncode,0);self.assertEqual(out.read_text(),"ordinary_state=passed\n")
            for extra,requested in (([],True),([ordinary],False),([ordinary,ordinary],True),([{**passed,"proof":{**passed["proof"],"cleanup_complete":False}}],True),([{**ordinary,"proof":{**ids,"cycle_id":"0"*64}}],True)):
                self.assertNotEqual(run(extra,requested).returncode,0);self.assertFalse(out.exists())

    def test_ordinary_preflight_precedes_acquisition_and_stays_disabled(self):
        wrapper=(ROOT/"scripts/b1_guest_suspend/run_packaged_preview.sh").read_text()
        self.assertLess(wrapper.index("host.py --ordinary-admission-only"),wrapper.index("sudo apt-get"))
        self.assertIn('if [[ "${PB_B1_ORDINARY_SUSPEND_REVIEWED:-}" == 1 ]]',wrapper)
        with patch.object(host,"REVIEWED_ORDINARY_BASE_PROOF",None),patch.dict(os.environ,{"PB_B1_ORDINARY_SUSPEND_REVIEWED":"1","PB_B1_PACKAGED_SUSPEND_REVIEWED":"1"}),patch.object(host,"git") as git:
            with self.assertRaisesRegex(RuntimeError,"ordinary base packaged proof not reviewed"):host.ordinary_requested()
            git.assert_not_called()
        with patch.dict(os.environ,{"PB_B1_ORDINARY_SUSPEND_REVIEWED":"0"}),patch.object(host,"git") as git:
            self.assertFalse(host.ordinary_requested());git.assert_not_called()


    def test_actual_review_record_guard_keeps_ordinary_explicitly_scoped(self):
        proof=host.REVIEWED_ORDINARY_BASE_PROOF
        self.assertEqual(proof["preview"],"5298320e7d6254625255c7f2ee594ef321de41c4")
        self.assertEqual(proof["source_head"],"820915660c371baa8ef04244a579c8326a377579")
        self.assertEqual(proof["source"]["calibration"]["suspend_ms"],69984)
        self.assertEqual(proof["optional_terminal"],"qualified_fixture_only")
        results=[f'{proof["tree"]} {proof["base"]} {proof["source_head"]}\n'.encode(),(proof["tree"]+"\n").encode(),b""]
        with patch.object(host,"git",side_effect=results):
            host.ordinary_base_admission(proof)
        wrapper=(ROOT/"scripts/b1_guest_suspend/run_packaged_preview.sh").read_text()
        workflow=(ROOT/".github/workflows/desktop-linux.yml").read_text()
        self.assertIn("PB_OPTIONAL_PACKAGE_SHA",wrapper)
        self.assertIn(proof["preview"],wrapper)
        self.assertIn("PB_B1_ORDINARY_SUSPEND_REVIEWED: '1'",workflow)
        self.assertIn("B1_ORDINARY_GUEST_OPTIONAL_RESULT=qualified_challenge_only",workflow)
        self.assertIn("B1_ORDINARY_GUEST_OPTIONAL_RESULT=held",workflow)
