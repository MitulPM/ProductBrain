import unittest
from unittest import mock
from scripts.b1_guest_suspend import protected_stock_actuator as probe
from scripts.b1_guest_suspend import protected_recipient_service as service

class StockActuator(unittest.TestCase):
    def test_guard_holds_before_mutation(self):
        with mock.patch.object(service,'stock_guest_guard',side_effect=service.Held),mock.patch.object(probe.root,'create_directory',side_effect=AssertionError):
            with self.assertRaises(service.Held):probe.run()

    def test_distinct_stock_only_argv_and_receipt(self):
        argv=probe.argv()
        self.assertIn('--unit='+probe.UNIT,argv)
        self.assertIn('--property=PrivateNetwork=yes',argv)
        self.assertIn('--property=RestrictAddressFamilies=AF_UNIX',argv)
        binding=next(x for x in argv if x.startswith("--property=BindReadOnlyPaths="))
        self.assertIn(str(probe.RUN)+":/run:norbind",binding)
        self.assertNotIn(" /run:/run",binding)
        self.assertIn("--property=MountAPIVFS=yes",argv)
        self.assertIn("--property=MountFlags=private",argv)
        blocked=next(x for x in argv if x.startswith("--property=InaccessiblePaths="))
        self.assertEqual(set(blocked.split("=",2)[2].split()),{"+"+x for x in probe._STOCK_BLOCKED})
        self.assertEqual(argv[-1],str(probe.CHILD))
        self.assertFalse(probe.RESULT['qualifies_recipient'])
        self.assertFalse(probe.RESULT['qualifies_product'])
        self.assertFalse(probe.RESULT['codex_startup_bound'])
        with self.assertRaises(service.Held):service.qualified_launch_argv()

    def test_absent_only(self):
        row={'MainPID':'0','ActiveState':'inactive','ControlGroup':'','InvocationID':'','LoadState':'not-found'}
        self.assertTrue(probe.absent(row))
        self.assertFalse(probe.absent({**row,'MainPID':'1'}))
        self.assertFalse(probe.absent({**row,'LoadState':'loaded'}))

    def test_exact_unit_failure_status_projection_no_raw_info(self):
        row={"LoadState":"loaded","ActiveState":"failed","InvocationID":"a"*32,
             "Result":"exit-code","ExecMainCode":"1","ExecMainStatus":"226"}
        encode=lambda v:("\n".join(k+"="+value for k,value in v.items())+"\n").encode()
        self.assertEqual(probe.failure_stage(encode(row)),"systemd_namespace")
        self.assertEqual(probe.failure_stage(encode({**row,"ExecMainStatus":"217"})),"systemd_user")
        self.assertEqual(probe.failure_stage(encode({**row,"ExecMainStatus":"3"})),"systemd_child_exit")
        with self.assertRaises(service.Held):probe.failure_stage(encode({**row,"InvocationID":"0"*32}))
        with self.assertRaises(service.Held):probe.failure_stage(encode({**row,"extra":"/private/path"}))

    def test_namespace_failure_detail_is_fixed_exact_invocation_only(self):
        import json
        base={"_UID":"0","UNIT":probe.UNIT,"INVOCATION_ID":"a"*32,
              "MESSAGE":"Failed to set up mount namespacing: /run/host/.os-release-stage: No such file or directory"}
        encode=lambda row:json.dumps(row).encode()+b"\n"
        self.assertEqual(probe.namespace_failure_detail(encode(base),"a"*32),"systemd_namespace_missing_run")
        for path,category in (("/dev/shm","missing_shared"),("/sys/kernel/security","missing_kernel"),
                              ("/unknown/private/path","missing_other")):
            row={**base,"MESSAGE":f"Failed to set up mount namespacing: {path}: No such file or directory"}
            self.assertEqual(probe.namespace_failure_detail(encode(row),"a"*32),"systemd_namespace_"+category)
        permission={**base,"MESSAGE":"Failed to set up mount namespacing: /private/path: Permission denied"}
        self.assertEqual(probe.namespace_failure_detail(encode(permission),"a"*32),"systemd_namespace_permission")
        for row in ({**base,"_UID":"65533"},{**base,"UNIT":"other.service"},
                    {**base,"INVOCATION_ID":"b"*32},{**base,"_SYSTEMD_INVOCATION_ID":"b"*32},
                    {**base,"MESSAGE":"Failed to set up mount namespacing: /private/path: secret"}):
            self.assertEqual(probe.namespace_failure_detail(encode(row),"a"*32),"systemd_namespace")
        self.assertEqual(probe.namespace_failure_detail(encode(base)*2,"a"*32),"systemd_namespace")

    def test_fresh_run_backing_only_exact_synthetic_destinations(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as temp:
            path=Path(temp)/"run"
            def make_dir(p,uid=0,mode=0o555):
                self.assertEqual(uid,0);p.mkdir(mode=mode)
            def make_file(p,raw,mode):
                self.assertEqual(raw,b"");p.write_bytes(raw);p.chmod(mode)
            with mock.patch.object(probe.root,"create_directory",side_effect=make_dir),mock.patch.object(probe.root,"create_file",side_effect=make_file),mock.patch.object(probe.root,"root_directory"):
                self.assertEqual(probe.prepare_run_backing(path),probe.isolation.pin(path.lstat()))
                self.assertTrue((path/"host/.os-release-stage").is_dir())
                self.assertTrue((path/"systemd/incoming").is_dir())
                self.assertEqual((path/"productbrain-context/broker.sock").read_bytes(),b"")
                self.assertFalse((path/"dbus").exists())
                with self.assertRaises(FileExistsError):probe.prepare_run_backing(path)

    def test_stock_identity_uses_only_exact_sysusers_and_locked_nss(self):
        from pathlib import Path
        from types import SimpleNamespace
        from contextlib import ExitStack
        import pwd,grp,spwd
        name=probe.STOCK_IDENTITY;uid=service.UID
        user=SimpleNamespace(pw_uid=uid,pw_gid=uid,pw_name=name,pw_dir=probe.STOCK_HOME,pw_shell=probe.STOCK_SHELL)
        group=SimpleNamespace(gr_gid=uid,gr_name=name,gr_mem=[])
        shadow=SimpleNamespace(sp_namp=name,sp_pwdp="!*")
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(service,'stock_guest_guard'))
            stack.enter_context(mock.patch.object(probe,'SOURCE',Path(probe.__file__).resolve().parent))
            stack.enter_context(mock.patch.object(probe,'unit',return_value={'MainPID':'0','ActiveState':'inactive','ControlGroup':'','InvocationID':'','LoadState':'not-found'}))
            stack.enter_context(mock.patch.object(probe.os.path,'lexists',return_value=False))
            processes=stack.enter_context(mock.patch.object(probe,'no_stock_process'))
            run=stack.enter_context(mock.patch.object(probe.subprocess,'run',return_value=SimpleNamespace(returncode=0)))
            for module,key,record in ((pwd,'getpwnam',user),(pwd,'getpwuid',user),(grp,'getgrnam',group),(grp,'getgrgid',group),(spwd,'getspnam',shadow)):
                stack.enter_context(mock.patch.object(module,key,side_effect=[KeyError(),record]))
            stack.enter_context(mock.patch.object(probe.os,'getgrouplist',return_value=[uid]))
            probe.provision_stock_identity()
            self.assertEqual(processes.call_count,2)
            args,kwargs=run.call_args
            self.assertEqual(args[0],['/usr/bin/systemd-sysusers','--inline',f'g {name} {uid}',f'u {name} {uid}:{uid} "Disposable stock probe" /nonexistent /usr/sbin/nologin'])
            self.assertEqual(kwargs['env'],probe.ENV)
            self.assertEqual(kwargs['timeout'],5)
            self.assertEqual(probe.STAGE,'identity_verified')

    def test_identity_preflight_refuses_existing_name_before_process_launch(self):
        from pathlib import Path
        import pwd
        with mock.patch.object(service,'stock_guest_guard'),mock.patch.object(probe,'SOURCE',Path(probe.__file__).resolve().parent),mock.patch.object(probe,'absent',return_value=True),mock.patch.object(probe,'unit'),mock.patch.object(probe.os.path,'lexists',return_value=False),mock.patch.object(pwd,'getpwnam',return_value=object()),mock.patch.object(probe.subprocess,'run',side_effect=AssertionError):
            with self.assertRaises(service.Held):probe.provision_stock_identity()
            self.assertEqual(probe.STAGE,'identity_absent')

    def test_stock_mount_projection_requires_inaccessible_shared_and_ro_api_mounts(self):
        def rows(changes=None,extra=None):
            names=sorted(probe.isolation.REQUIRED|probe._STOCK_BLOCKED|{"/run"})
            values={p:("tmpfs","rw" if p in probe._STOCK_WRITABLE else "ro") for p in names}
            values["/proc"]=("proc","ro")
            values.update(changes or {});values.update(extra or {})
            return "\n".join(f"{i+1} 1 0:1 / {p} {flags} - {fs} none {flags}" for i,(p,(fs,flags)) in enumerate(values.items()))
        known=lambda path:probe._STOCK_DEVICES[path]
        good=lambda _:True
        self.assertEqual(len(probe._STOCK_BLOCKED),13)
        self.assertIsNone(probe.mount_issue(rows(),known,good))
        self.assertEqual(probe.mount_issue(rows({"/run":("tmpfs","rw")}),known,good),"mount_flags_other")
        self.assertEqual(probe.mount_issue("\n".join(r for r in rows().splitlines() if r.split()[4]!="/run"),known,good),"mount_required")
        self.assertEqual(probe.mount_issue(rows({"/dev/shm":("tmpfs","rw")}),known,good),"mount_stock_shared")
        self.assertEqual(probe.mount_issue(rows(),known,lambda _:False),"mount_stock_shared")
        self.assertEqual(probe.mount_issue(rows({"/proc":("proc","rw")}),known,good),"mount_flags_proc")
        self.assertEqual(probe.mount_issue(rows({"/dev":("tmpfs","rw")}),known,good),"mount_flags_dev")
        self.assertEqual(probe.mount_issue(rows(extra={"/unreviewed":("tmpfs","ro")}),known,good),"mount_unknown")
        self.assertEqual(probe.mount_issue(rows(extra={"/dev/null":("devtmpfs","ro")}),known,good),"mount_stock_devices")
        self.assertEqual(probe.mount_issue(rows(extra={"/dev/null":("devtmpfs","ro")}),lambda _:(8,0),good),"mount_device_identity")
        self.assertEqual(probe.mount_issue(rows({"/run/systemd/incoming":("tmpfs","rw")}),known,good),"mount_stock_propagation")
        self.assertEqual(probe.mount_issue(rows(),known,lambda p:p!="/run/systemd/incoming"),"mount_stock_propagation")
        propagated=rows().replace("/run/systemd/incoming ro -", "/run/systemd/incoming ro master:9 -")
        self.assertEqual(probe.mount_issue(propagated,known,good),"mount_stock_propagation")
        self.assertEqual(probe.mount_issue(rows().replace("/usr ro -","/usr ro shared:9 -"),known,good),"mount_stock_propagation")
        self.assertEqual(probe.mount_issue(rows().replace("/usr ro -","/usr ro master:9 -"),known,good),"mount_stock_propagation")
        self.assertEqual(probe.mount_issue(rows(),known,lambda p:p!="/sys/kernel/security"),"mount_stock_kernel")
        args=probe.argv()
        self.assertIn("--property=PrivateIPC=yes",args)
        self.assertIn("--property=ReadOnlyPaths=+/proc +/sys",args)
        self.assertIn("--property=MountFlags=private",args)
        self.assertIn("--property=InaccessiblePaths="+" ".join("+"+p for p in sorted(probe._STOCK_BLOCKED)),args)

    def test_mount_diagnostic_all_unknown_hashed_no_raw(self):
        import hashlib,json
        points=[("/private-synthetic/canary","ext4","rw"),("/run/credentials/"+probe.UNIT,"tmpfs","ro"),
                ("/dev/hugepages","hugetlbfs","rw"),("/dev/null","devtmpfs","ro"),("/sys/mystery","inventedfs","ro")]
        raw="\n".join(f"{i+1} 1 0:1 / {path} {mode} - {fs} ignored-source {mode}" for i,(path,fs,mode) in enumerate(points))
        result=probe.validate_mount_projection(probe.mount_projection(raw))
        self.assertEqual(len(result),len(points))
        self.assertEqual({v[0] for v in result},{hashlib.sha256(p.encode()).hexdigest() for p,_,_ in points})
        text=json.dumps(result)
        for p,_,_ in points:self.assertNotIn(p,text)
        self.assertNotIn("ignored-source",text)
        self.assertNotIn("inventedfs",text)
        self.assertIn("credentials",text)
        self.assertIsNone(probe.mount_projection(raw+"\n"+raw.splitlines()[0]))
        with self.assertRaises(service.Held):probe.validate_mount_projection(result+result)
