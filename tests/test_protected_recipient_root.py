import base64
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import protected_recipient_root as root
from scripts.b1_guest_suspend import protected_recipient_service as svc


def fixture():
    files={name:b"test source" for name in root.FILES}
    files["codex"]=b"\x7fELF\x02\x01"+b"\x00"*12+b"\x3e\x00"+b"\x00"*44
    start={"candidate":"a"*40,"tree":"b"*40,"run":"123","attempt":"1","state":"startup-observed",
           "binary_sha256":root.digest(files["codex"]),"qualifies_recipient":False,"qualifies_product":False}
    return start,files


class RootContract(unittest.TestCase):
    def test_exact_manifest_binds_all_source_and_startup(self):
        start,files=fixture()
        raw=root.canonical(start)
        self.assertEqual(root.startup_record(raw,root.digest(raw)),start)
        row=root.payload_record(start,files);data=root.canonical(row)
        self.assertEqual(root.manifest(data,root.digest(data)),row)
        files["codex"]+=b"x"
        with self.assertRaises(svc.Held):root.payload_record(start,files)

    def test_reject_extras_and_forged_startup(self):
        start,files=fixture();start["qualifies_recipient"]=True
        raw=root.canonical(start)
        with self.assertRaises(svc.Held):root.startup_record(raw,root.digest(raw))
        start["qualifies_recipient"]=False
        row=root.payload_record(start,files);row["files"]["extra"]={"sha256":"c"*64,"size":1}
        data=root.canonical(row)
        with self.assertRaises(svc.Held):root.manifest(data,root.digest(data))

    def test_combined_readonly_bind_config_and_broker(self):
        binds=[arg for arg in svc.fixed_launch_argv() if arg.startswith("--property=BindReadOnlyPaths=")]
        self.assertEqual(len(binds),1)
        self.assertIn(str(svc.CONFIG_SOURCE)+":"+str(svc.CONFIG),binds[0])
        self.assertIn(str(svc.BROKER)+":"+str(svc.INNER_BROKER),binds[0])
        self.assertIn("/usr:/usr",binds[0])

    def test_exact_public_lock_only(self):
        integrity=root.PLATFORM_INTEGRITY
        base="https://registry.npmjs.org/@openai/codex/-/codex-"
        packages={"node_modules/@openai/codex":{"version":root.PACKAGE,"resolved":base+root.PACKAGE+".tgz",
                    "integrity":root.WRAPPER_INTEGRITY,"optionalDependencies":{"@openai/codex-linux-x64":"npm:@openai/codex@"+root.PLATFORM_VERSION}},
                  root.PLATFORM:{"name":"@openai/codex","version":root.PLATFORM_VERSION,
                    "resolved":base+root.PLATFORM_VERSION+".tgz","integrity":integrity}}
        value={"lockfileVersion":3,"packages":packages}
        self.assertTrue(root.lock_identity(root.canonical(value)))
        packages[root.PLATFORM]["integrity"]="sha512-"+base64.b64encode(b"x"*64).decode()
        with self.assertRaises(svc.Held):root.lock_identity(root.canonical(value))
        packages[root.PLATFORM]["integrity"]=root.PLATFORM_INTEGRITY
        packages[root.PLATFORM]["version"]=root.PACKAGE
        with self.assertRaises(svc.Held):root.lock_identity(root.canonical(value))
        packages[root.PLATFORM]["version"]=root.PLATFORM_VERSION
        packages[root.PLATFORM]["resolved"]="https://foreign.invalid/codex.tgz"
        with self.assertRaises(svc.Held):root.lock_identity(root.canonical(value))

    def test_hard_disabled_without_touching_guest_or_host(self):
        with patch.object(svc,"stock_guest_guard") as guard,patch.object(root,"read_exact") as read:
            with self.assertRaises(svc.Held):root.prepare_root("a"*64,"b"*40,"c"*40,"d"*32,123)
            with self.assertRaises(svc.Held):root.create_transport(None,b"",None)
            guard.assert_not_called();read.assert_not_called()

    def test_actual_pinned_bound_does_not_admit_synthetic_elf(self):
        start,files=fixture()
        self.assertEqual(svc.MAX_BINARY,321244472)
        self.assertEqual(svc.PINNED_BINARY_SHA256,"ad83b94c093f0cdd8176a6bc8005a461bdf23a759863e157d40f562b8a9d664d")
        with self.assertRaises(svc.Held):root.pinned_binary(files["codex"],start["binary_sha256"])
        with self.assertRaises(svc.Held):root.pinned_binary(files["codex"],svc.PINNED_BINARY_SHA256)
