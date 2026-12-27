"""Synthetic provisioning contract; never mounts, installs or starts a VM."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import hashlib
from scripts.b1_guest_suspend import gui_offline_bundle as bundle
from scripts.b1_guest_suspend import gui_offline_guest as guest

NOW=datetime(2026,12,27,8,tzinfo=timezone.utc)


class OfflineBundleContract(TestCase):
    def test_release_index_signature_metadata_freshness_and_hash(self):
        raw=b"Origin: Ubuntu\nSuite: noble-updates\nCodename: noble\nDate: Sat, 26 Dec 2026 05:40:00 UTC\nSHA256:\n "+b"a"*64+b" 100 main/binary-amd64/Packages\n"
        self.assertEqual(bundle.release_hashes(raw,"noble-updates",NOW)["main/binary-amd64/Packages"],("a"*64,100))
        for bad in (raw.replace(b"Ubuntu",b"Other"),raw.replace(b"26 Dec",b"16 Dec"),
                    raw+b"Valid-Until: Sat, 26 Dec 2026 07:40:00 UTC\n",
                    raw+b" "+b"b"*64+b" 100 main/binary-amd64/Packages\n"):
            with self.assertRaises(bundle.Held):bundle.release_hashes(bad,"noble-updates",NOW)

    def test_selected_stock_bytes_exact_signed_metadata(self):
        sha="a"*64
        raw=f"Package: xvfb\nVersion: 1:2.3-4\nArchitecture: amd64\nSHA256: {sha}\nSize: 10\nInstalled-Size: 12\n".encode()
        key=("xvfb","1:2.3-4","amd64");index=bundle.stock_index(raw,{key})
        item={"name":key[0],"version":key[1],"arch":key[2],"sha256":sha,"size":10,"installed_kib":12,"index":"noble-main","file":sha+".deb"}
        self.assertEqual(bundle.exact_stock([item],{"noble-main":index}),{key})
        for bad in ({**item,"size":11},{**item,"sha256":"b"*64},{**item,"file":"../x.deb"},{**item,"arch":"arm64"}):
            with self.assertRaises(bundle.Held):bundle.exact_stock([bad],{"noble-main":index})
        with self.assertRaises(bundle.Held):bundle.exact_stock([item,item],{"noble-main":index})
        with self.assertRaises(bundle.Held):bundle.stock_index(raw+b"SHA256: "+b"b"*64+b"\n",{key})

    def test_actual_baseline_and_add_only_plan(self):
        raw=b"sysbase:amd64 1.2\nother 2.3\n"
        baseline=bundle.baseline_manifest(raw)
        actual=bundle.installed_status(b"sysbase:amd64\t1.2\tamd64\tii \nother\t2.3\tall\tii \n")
        bundle.exact_baseline(baseline,actual)
        with self.assertRaises(bundle.Held):bundle.exact_baseline(baseline,{"sysbase":("1.3","amd64"),"other":("2.3","all")})
        with self.assertRaises(bundle.Held):bundle.exact_baseline(baseline,{"sysbase":("1.2","all"),"other":("2.3","all")})
        with self.assertRaises(bundle.Held):bundle.baseline_manifest(raw+b"sysbase 1.3\n")
        with self.assertRaises(bundle.Held):bundle.installed_status(b"sysbase\t1.2\tamd64\tri \n")
        tools={name:("1","amd64") for name in bundle.REQUIRED_TOOLS}
        additions=bundle.exact_additions(tools,{("extra","1","all")},("product-brain","0.0.3","amd64"))
        plan=b"Inst product-brain (0.0.3 local-deb [amd64])\nInst extra (1 Ubuntu:noble [all])\nConf extra (1 Ubuntu:noble [all])\n"
        self.assertEqual(bundle.simulated_plan(plan,additions),additions)
        for bad in (plan.replace(b"Inst extra (1",b"Inst extra [0] (1"),
                    plan+b"Remv systemd [1]\n",plan.replace(b"0.0.3",b"0.0.4"),plan.splitlines()[0]+b"\n",
                    plan+b"Inst stray (1 Ubuntu:noble [amd64])\n"):
            with self.assertRaises(bundle.Held):bundle.simulated_plan(bad,additions)
        with self.assertRaises(bundle.Held):bundle.exact_additions(tools,{("xvfb","2","amd64")},("product-brain","0.0.3","amd64"))

    def test_digest_refuses_symlink_empty_or_changed_content(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);p=root/"package";p.write_bytes(b"sample")
            self.assertEqual(bundle.digest(p,30),(hashlib.sha256(b"sample").hexdigest(),6))
            link=root/"link";link.symlink_to(p)
            with self.assertRaises(bundle.Held):bundle.digest(link,30)
            with self.assertRaises(bundle.Held):bundle.digest(p,5)

    def test_guest_refuses_before_install_on_wrong_actual_baseline_or_plan(self):
        candidate={"installed_kib":1}
        with TemporaryDirectory() as directory:
            root=Path(directory);temp=root/"temp";temp.mkdir()
            before={"systemd":("1","amd64")}
            with mock.patch.object(guest,"verified_status",side_effect=bundle.Held("wrong baseline")),mock.patch.object(guest,"query_status",return_value=before),mock.patch.object(guest,"command") as cmd:
                with self.assertRaises(bundle.Held):guest.install_offline(root,{"systemd":("2",None)},{},candidate,[],temp,"a"*64)
                cmd.assert_not_called()
            with mock.patch.object(guest,"verified_status",return_value=before),mock.patch.object(guest,"query_status",return_value=before),mock.patch.object(guest.shutil,"disk_usage",return_value=mock.Mock(free=10**12)),mock.patch.object(guest,"validate_apt_dump"),mock.patch.object(guest,"command",return_value=b"Remv systemd [1]\n") as cmd:
                with self.assertRaises(bundle.Held):guest.install_offline(root,{"systemd":("1",None)},{"product-brain":("0.0.3","amd64")},candidate,[],temp,"a"*64)
                self.assertEqual(cmd.call_count,2)
                self.assertIn("-s",cmd.call_args.args[0])
                self.assertNotIn("-y",cmd.call_args.args[0])

    def test_solver_hint_and_plan_reject_upgrade_unknown_or_unneeded_package(self):
        from scripts.b1_guest_suspend import gui_offline_transport as host
        baseline={"systemd":("1",None)}
        metadata={("systemd","1","amd64"):{"Architecture":"amd64","Provides":"init"}}
        hint=host.solver_hint(baseline,metadata)
        self.assertIn("Version: 1\n",hint);self.assertIn("Provides: init\n",hint)
        candidate=("product-brain","0.0.3","amd64")
        tools=set(bundle.REQUIRED_TOOLS)
        stock={(name,"1","amd64"):{} for name in tools}
        lines=[b"Inst product-brain (0.0.3 local-deb [amd64])"]+[f"Inst {name} (1 Ubuntu:noble [amd64])".encode() for name in tools]
        raw=b"\n".join(lines)+b"\n"
        self.assertEqual(set(host.fresh_solver_plan(raw,baseline,stock,candidate)),tools|{"product-brain"})
        for bad in (raw+b"Inst systemd [1] (2 Ubuntu:noble [amd64])\n",raw+b"Remv systemd [1]\n",
                    raw+b"Inst stray (1 Ubuntu:noble [amd64])\n",raw.splitlines()[0]+b"\n"):
            with self.assertRaises(bundle.Held):host.fresh_solver_plan(bad,baseline,stock,candidate)

    def test_actual_local_dpkg_archive_metadata_and_exact_executable_bytes(self):
        from scripts.b1_guest_suspend import gui_offline_transport as host
        import shutil, subprocess
        if not shutil.which("dpkg-deb"):self.skipTest("stock dpkg-deb unavailable")
        with TemporaryDirectory() as directory:
            root=Path(directory);pkg=root/"pkg";(pkg/"DEBIAN").mkdir(parents=True)
            (pkg/"DEBIAN/control").write_text("Package: product-brain\nVersion: 0.0.3\nArchitecture: amd64\nMaintainer: Example <test@example.invalid>\nInstalled-Size: 1\nDepends: libc6\nDescription: Synthetic package witness\n")
            engine=pkg/"usr/lib/productbrain/engine/productbrain-engine";engine.parent.mkdir(parents=True);engine.write_bytes(b"synthetic engine");engine.chmod(0o755)
            binary=pkg/"usr/bin/productbrain";binary.parent.mkdir(parents=True);binary.write_bytes(b"synthetic binary");binary.chmod(0o755)
            artifact=root/"candidate.deb"
            subprocess.run(["dpkg-deb","--build",str(pkg),str(artifact)],capture_output=True,check=True,timeout=20)
            env={"PATH":"/usr/bin:/bin","LANG":"C","HOME":directory}
            self.assertEqual(host.package_metadata(artifact,env),(("product-brain","0.0.3","amd64"),1))
            self.assertEqual(guest.package_metadata(artifact),(("product-brain","0.0.3","amd64"),1))
            got_engine,got_binary=host.archive_identity(artifact,root,env)
            self.assertEqual(got_engine,(hashlib.sha256(engine.read_bytes()).hexdigest(),engine.stat().st_size))
            self.assertEqual(got_binary,(hashlib.sha256(binary.read_bytes()).hexdigest(),binary.stat().st_size))

    def test_private_apt_bootstrap_config_values_and_hook_refusal(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            source=root/"list";lists=root/"lists";status=root/"status";archives=root/"archives"
            config,values=bundle.private_apt_config(root,source,lists,status,archives)
            self.assertIn("Dir::Etc::parts",config.read_text())
            raw=config.read_bytes()
            bundle.validate_apt_dump(raw,values)
            with self.assertRaises(bundle.Held):bundle.validate_apt_dump(raw+b'APT::Update::Post-Invoke:: "host hook";\n',values)
            with self.assertRaises(bundle.Held):bundle.validate_apt_dump(raw.replace(str(status).encode(),b"/var/lib/dpkg/status"),values)

    def test_normal_launch_helper_never_claims_network_or_worker_trace(self):
        src=(Path(__file__).resolve().parents[1]/"scripts/b1_guest_suspend/gui_offline_guest.py").read_text()
        driver=(Path(__file__).resolve().parents[1]/"scripts/b1_guest_suspend/gui_first_launch_driver.py").read_text()
        self.assertIn('"provider_trace_observed":False',src)
        self.assertIn('"owned_worker_trace_observed":False',driver)
        self.assertIn('ui.activate(first,window,keyboard,"Quit")',driver)
        self.assertIn("verify_empty(workspace,owner_live=True)",driver)
        self.assertNotIn("launch_installed_first_use(",src[src.index("def run(expected_bundle"):])

    def test_parent_owned_driver_output_limit_exit_and_deadline(self):
        import subprocess,sys,time
        def run(code,timeout=.5,cap=64):
            proc=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,umask=0o077)
            try:return guest.read_driver_output(proc,time.monotonic()+timeout,cap)
            finally:guest.stop_owned_driver(proc)
        self.assertEqual(run("import os;os.write(1,b'exact')"),b'exact')
        for code in ("import os;os.write(1,b'x'*65)","import os;os.write(1,b'exact');raise SystemExit(2)","import time;time.sleep(5)"):
            with self.subTest(code=code),self.assertRaises((bundle.Held,subprocess.TimeoutExpired)):run(code)
        src=(Path(guest.__file__).read_text())
        self.assertNotIn('RLIMIT_FSIZE',src)
        self.assertIn('stdout=subprocess.PIPE',src)
        self.assertIn('umask=0o077',src)

    def test_actual_signed_index_optional_installed_size_not_defaulted(self):
        from scripts.b1_guest_suspend import gui_offline_transport as transport
        # Official Noble main row 1871 omits optional Installed-Size:
        # libc6-arm64-cross 2.39-0ubuntu8cross1 all. Synthetic digest here;
        # actual signature/hash verified package fixture separately.
        row={"Package":"libc6-arm64-cross","Version":"2.39-0ubuntu8cross1","Architecture":"all",
             "SHA256":"a"*64,"Size":"1197434","Provides":"libc6-arm64"}
        key=("libc6-arm64-cross","2.39-0ubuntu8cross1","all")
        stock={};metadata={};sources={}
        transport.retain_index_row(row,"noble-main",stock,metadata,sources)
        self.assertEqual(stock[key],("a"*64,1197434,None))
        self.assertEqual(metadata[key],row)
        candidate=("product-brain","0.0.3","amd64")
        plan={"product-brain":candidate,"libc6-arm64-cross":key}
        with self.assertRaises(bundle.Held):transport.exact_eligible_plan(plan,candidate,stock)
        # The same authenticated archive may acquire known size only from
        # another exact signed entry, never an estimate or guessed zero.
        known={**row,"Installed-Size":"200"}
        transport.retain_index_row(known,"noble-updates-main",stock,metadata,sources)
        self.assertEqual(stock[key],("a"*64,1197434,200))
        self.assertEqual(sources[key],"noble-updates-main")
        transport.exact_eligible_plan(plan,candidate,stock)
        transport.retain_index_row(row,"noble-security-main",stock,metadata,sources)
        self.assertEqual(sources[key],"noble-updates-main")
        for bad in ({**known,"SHA256":"b"*64},{**known,"Size":"1"},{**known,"Installed-Size":"201"},
                    {**known,"Installed-Size":"unknown"}):
            with self.assertRaises(bundle.Held):transport.retain_index_row(bad,"noble-main",stock,metadata,sources)
        # Guest selected validation is unchanged and rejects omitted size.
        raw="".join(f"{k}: {v}\n" for k,v in row.items()).encode()
        with self.assertRaises((KeyError,bundle.Held)):bundle.stock_index(raw,{key})
