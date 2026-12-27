import base64
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import seal_protected_startup_receipt as receipt,protected_recipient_service as service


class StartupReceiptTest(unittest.TestCase):
    def test_exact_startup_only_no_confinement_or_truthy_flags(self):
        value={"kind":"codex-startup-characterization","qualifies_recipient":False,"qualifies_product":False,
               "confined":False,"complete_trace":False,"state":"startup-observed",
               "call_categories":{"file":1,"process":1,"network":1,"memory":1,"runtime":1,
                                  "other":1,"unparsed":0,"resumed":0,"signals_or_exits":1},
               "first_path_classes":dict.fromkeys(("pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"),0)}
        self.assertEqual(receipt.projection(json.dumps(value).encode()),value)
        for bad in ({"state":"stream-timeout"},{"confined":True},{"qualifies_product":0},{"call_categories":{"other":0}},
                    {"first_path_classes":{"raw_path":1}},{"extra":"private"}):
            with self.assertRaises(service.Held):receipt.projection(json.dumps({**value,**bad}).encode())

    def test_actual_rev3_startup_projection_is_admitted(self):
        value={"call_categories":{"file":1407,"memory":2128,"network":21,"other":4,"process":197,
                "resumed":3533,"runtime":3385,"signals_or_exits":34,"unparsed":1},
               "complete_trace":False,"confined":False,"first_path_classes":{"device":9,"disposable":618,
                "other_absolute":289,"pinned_binary":2,"proc":16,"system_config":84,"system_library":381,"unresolved":8},
               "kind":"codex-startup-characterization","qualifies_product":False,"qualifies_recipient":False,"state":"startup-observed"}
        self.assertEqual(receipt.projection(json.dumps(value).encode()),value)

    def test_seal_file_chain_exact_receipt_and_no_overwrite(self):
        # Disposable files only. The actual hosted draft/checkout guard is
        # independently verified by CI; this test exercises the real filesystem
        # and receipt logic without creating a guest or launching any process.
        root=receipt.root
        with tempfile.TemporaryDirectory() as tmp:
            runner=Path(tmp).resolve()
            logdir=runner/"pb-startup-receipt-test"
            logdir.mkdir(mode=0o700)
            log=logdir/"startup.log"
            row={"kind":"codex-startup-characterization","qualifies_recipient":False,"qualifies_product":False,
                 "confined":False,"complete_trace":False,"state":"startup-observed",
                 "call_categories":dict.fromkeys(("file","process","network","memory","runtime","other","unparsed","resumed","signals_or_exits"),1),
                 "first_path_classes":dict.fromkeys(("pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"),0)}
            log.write_bytes(root.canonical(row)+b"\n")
            prefix=runner/root.PREFIX
            binary=prefix/root.BINARY
            binary.parent.mkdir(parents=True)
            image=b"\x7fELF\x02\x01"+b"\x00"*12+b"\x3e\x00"+b"\x00"*44
            binary.write_bytes(image)
            expected=root.digest(image)
            lock=prefix/"package-lock.json"
            base="https://registry.npmjs.org/@openai/codex/-/codex-"
            packages={"node_modules/@openai/codex":{"version":root.PACKAGE,"resolved":base+root.PACKAGE+".tgz",
                       "integrity":root.WRAPPER_INTEGRITY,"optionalDependencies":{"@openai/codex-linux-x64":"npm:@openai/codex@"+root.PLATFORM_VERSION}},
                      root.PLATFORM:{"name":"@openai/codex","version":root.PLATFORM_VERSION,"resolved":base+root.PLATFORM_VERSION+".tgz",
                       "integrity":"sha512-"+base64.b64encode(b"x"*64).decode()}}
            lock.write_bytes(root.canonical({"lockfileVersion":3,"packages":packages}))
            out=runner/receipt.RECEIPT_DIR/"receipt.json"
            env={"RUNNER_TEMP":str(runner),"PB_CODEX_FIXTURE_EXE":str(binary),"GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1"}
            with patch.dict(os.environ,env,clear=True),patch.object(receipt.host,"guard") as guard,patch.object(receipt.host,"git",return_value=b"b"*40+b"\n"):
                with self.assertRaises(service.Held):receipt.seal(log,"c"*64)
                self.assertEqual(receipt.STAGE,"binary_digest")
                self.assertFalse(out.parent.exists())
                log.write_bytes(root.canonical(row)+b"\n\n")
                with self.assertRaises(service.Held):receipt.seal(log,expected)
                self.assertEqual(receipt.STAGE,"log_file")
                self.assertFalse(out.parent.exists())
                log.write_bytes(root.canonical(row)+b"\n")
                sha=receipt.seal(log,expected)
                original=out.read_bytes()
                self.assertEqual(root.startup_record(original,sha),{"candidate":"a"*40,"tree":"b"*40,"run":"123","attempt":"1",
                                    "binary_sha256":expected,"state":"startup-observed","qualifies_product":False,"qualifies_recipient":False})
                self.assertEqual(stat.S_IMODE(out.stat().st_mode),0o400)
                self.assertEqual(stat.S_IMODE(out.parent.stat().st_mode),0o700)
                with self.assertRaises(FileExistsError):receipt.seal(log,expected)
                self.assertEqual(out.read_bytes(),original)
                self.assertEqual(guard.call_count,4)
