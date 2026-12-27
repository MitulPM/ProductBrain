"""Offline structural witness only. Actual signature/hash proof is hosted."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from scripts.b1_guest_suspend import package_indexes_preflight as preflight


class SignedIndexPreflight(TestCase):
    def test_admission_holds_before_any_acquisition(self):
        with mock.patch.object(preflight,"guard",side_effect=ValueError("private")):
            with mock.patch.object(preflight,"command") as command, mock.patch.object(preflight,"package_indexes") as verify:
                self.assertEqual(preflight.preflight(),{"stage":"admission","state":"held","qualifies_product":False})
                command.assert_not_called();verify.assert_not_called()

    def test_closed_sources_and_same_verifier_private_cleanup(self):
        with TemporaryDirectory() as folder:
            runner=Path(folder).resolve()
            calls=[]
            @contextmanager
            def keyring(root,kind):
                self.assertEqual(kind,"archive")
                path=root/"pinned.gpg";path.write_bytes(b"test only")
                try:yield path
                finally:path.unlink()
            def command(args,env,timeout=20):
                self.assertEqual(set(env),{"PATH","LANG","LC_ALL","HOME","TMPDIR","APT_CONFIG"})
                root=Path(env["HOME"]);self.assertEqual(root.parent.parent,runner)
                source=(root/"ubuntu.list").read_text()
                self.assertEqual(source,"".join(f"deb [arch=amd64 signed-by={root/'pinned.gpg'}] {url} {suite} main universe\n" for suite,url in sorted(preflight.URLS.items())))
                calls.append(args)
                if args==["/usr/bin/apt-config","dump"]:
                    return Path(env["APT_CONFIG"]).read_bytes()
                self.assertEqual(args[0],"/usr/bin/apt-get")
                self.assertEqual(args[-2:],["APT::Update::Error-Mode=any","update"])
                self.assertEqual(timeout,100)
                self.assertIn("APT::Get::AllowUnauthenticated=false",args)
                return b"not reported"
            def indexes(lists,bundle,temporary,env,now):
                self.assertEqual(lists,temporary/"lists")
                self.assertEqual(bundle.parent,temporary.parent)
                self.assertEqual(len(calls),2)
                self.assertIsNotNone(now.tzinfo)
                return ([{"suite":suite,"component":component} for suite in preflight.URLS for component in preflight.COMPONENTS],
                        {"test":1},{"test":2},{"test":3})
            with mock.patch.dict("os.environ",{"RUNNER_TEMP":str(runner)}), mock.patch.object(preflight,"guard"),                     mock.patch.object(preflight,"stock_keyring_snapshot",keyring), mock.patch.object(preflight,"command",command),                     mock.patch.object(preflight,"package_indexes",indexes):
                self.assertEqual(preflight.preflight(),{"stage":"package_indexes","state":"passed","qualifies_product":False})
                self.assertEqual(list(runner.iterdir()),[])
            calls.clear()
            with mock.patch.dict("os.environ",{"RUNNER_TEMP":str(runner)}), mock.patch.object(preflight,"guard"),                     mock.patch.object(preflight,"stock_keyring_snapshot",keyring), mock.patch.object(preflight,"command",command),                     mock.patch.object(preflight,"package_indexes",side_effect=ValueError("private metadata")):
                self.assertEqual(preflight.preflight(),{"stage":"package_indexes","state":"held","qualifies_product":False})
                self.assertEqual(list(runner.iterdir()),[])

    def test_stock_solver_uses_exact_raw_status_and_holds_unknown_selected_size(self):
        import hashlib
        baseline=b"Package: perl\nStatus: install ok installed\nArchitecture: amd64\nVersion: 1\nProvides: perlapi-1\n"
        status_sha=hashlib.sha256(baseline).hexdigest()
        with TemporaryDirectory() as folder:
            runner=Path(folder).resolve()
            @contextmanager
            def keyring(root,kind):
                path=root/"keyring";path.write_bytes(b"synthetic")
                try:yield path
                finally:path.unlink()
            def auth(root):
                (root/preflight.IMAGE_NAME).write_bytes(b"synthetic image")
                (root/preflight.IMAGE_MANIFEST).write_bytes(b"perl 1\n")
                return "a"*64,1024
            def extract(image,manifest,*args,phase):
                phase("partition_geometry");phase("partition_label");phase("raw_identity")
                return baseline,status_sha
            def command(args,env,timeout=20):
                root=Path(env["HOME"])
                self.assertEqual((root/"status").read_bytes(),baseline)
                if args[0]=="/usr/bin/apt-config":return Path(env["APT_CONFIG"]).read_bytes()
                if args[-1]=="update":return b""
                self.assertIn("-s",args)
                self.assertNotIn("-y",args)
                if args[-1]=="check":return b""
                self.assertIn("--no-remove",args)
                self.assertIn("install",args)
                return b"\n".join(f"Inst {name} (1 Ubuntu:noble [amd64])".encode()
                                  for name in sorted(preflight.REQUIRED_TOOLS))+b"\n"
            indexes=[{"suite":suite,"component":component} for suite in preflight.URLS for component in preflight.COMPONENTS]
            metadata={(name,"1","amd64"):{} for name in preflight.REQUIRED_TOOLS}
            def actual_indexes(*args):
                stock={key:("a"*64,1,1) for key in metadata}
                return indexes,stock,metadata,{key:"noble-main" for key in metadata}
            with mock.patch.dict("os.environ",{"RUNNER_TEMP":str(runner)}),mock.patch.object(preflight,"guard"), \
                    mock.patch.object(preflight,"authenticate_image",auth),mock.patch.object(preflight.signed_image_status,"extract",extract), \
                    mock.patch.object(preflight,"stock_keyring_snapshot",keyring),mock.patch.object(preflight,"command",side_effect=command) as cmd, \
                    mock.patch.object(preflight,"package_indexes",side_effect=actual_indexes):
                self.assertEqual(preflight.preflight(stock_only=True),{"stage":"stock_solver","state":"passed","qualifies_product":False})
                self.assertEqual(list(runner.iterdir()),[])
                original=preflight.package_indexes.side_effect
                def unknown(*args):
                    idx,stock,meta,loc=original(*args)
                    stock[next(iter(stock))]=("a"*64,1,None)
                    return idx,stock,meta,loc
                preflight.package_indexes.side_effect=unknown
                self.assertEqual(preflight.preflight(stock_only=True),{"stage":"stock_solver_selected_size","state":"held","qualifies_product":False})
                self.assertTrue(all("-y" not in call.args[0] for call in cmd.call_args_list))
                def held(*args,phase):
                    phase("partition_label");raise ValueError("private raw path")
                with mock.patch.object(preflight.signed_image_status,"extract",held):
                    self.assertEqual(preflight.preflight(stock_only=True),{"stage":"partition_label","state":"held","qualifies_product":False})
