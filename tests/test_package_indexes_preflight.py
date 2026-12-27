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
