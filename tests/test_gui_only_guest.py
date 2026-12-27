import unittest
from pathlib import Path
from scripts.b1_guest_suspend import gui_only_host as h,gui_orchestration as o

class GUIOnlyTests(unittest.TestCase):
    def test_fixed_payload_and_device_policy(self):
        files,manifest=h.source_files(lambda p:p.encode())
        self.assertEqual(len(files),len(h.PATHS)+1)
        self.assertEqual(len(o.unique_json(manifest,65536)),len(h.PATHS))
        args=h.qemu_args(Path('/tmp/private'))
        self.assertEqual(args[args.index('-nic')+1],'none')
        self.assertEqual(sum('readonly=on' in a for a in args),2)
        from unittest.mock import patch
        with patch.dict(h.os.environ,{},clear=True),patch.object(h.host,"guard"):
            with self.assertRaises(o.Held):h.admit()
        with patch.object(h,"GUI_ONLY_REVIEWED",False),patch.dict(h.os.environ,{o.REVIEW_FLAG:"1"},clear=True),patch.object(h.host,"guard"):
            with self.assertRaises(o.Held):h.admit()
    def test_strict_serial_held_or_exact_privacy_held(self):
        rec={k:'a'*64 for k in o.ADMISSION_FIELDS-{'candidate','tree','driver_size','budget_seconds','guest_budget_seconds'}}
        rec.update(candidate='b'*40,tree='c'*40,driver_size=123,budget_seconds=800,guest_budget_seconds=600)
        held=h.MARKER+b'{"qualifies_product":false,"state":"held"}\n'+h.TERMINAL+b'\n'
        self.assertEqual(h.receipt(held,rec,'d'*64)['state'],'held')
        for bad in (held+held,held.replace(b'false',b'true'),held.replace(h.TERMINAL,b'unknown'),held.replace(b'false',b'0')):
            with self.assertRaises(o.Held):h.receipt(bad,rec,'d'*64)

    def test_success_digest_export_is_after_all_mandatory_status_checks(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        source=(root/"scripts/verify_desktop_linux.sh").read_text()
        end=source.index("test \"$discovery_status\" -eq 0")
        export=source.rindex("optional_package_sha=%s")
        self.assertGreater(export,end)
        self.assertIn("test \"$(sha256sum \"$root/candidate.deb\"",source[end:])
        self.assertIn("test \"$(sha256sum \"$generated_engine\"",source[end:])


    def test_guest_inventory_exact_and_verified_before_local_helper_imports(self):
        from scripts.b1_guest_suspend import gui_only_guest as guest,gui_only_host as host
        from pathlib import Path
        self.assertEqual(guest.NAMES,{Path(path).name for path in host.PATHS})
        text=Path(guest.__file__).read_text()
        body=text.split("def run(encoded,expected,source):",1)[1].split("if __name__",1)[0]
        self.assertLess(body.index("verify_exact("),body.index("from . import gui_orchestration"))
        self.assertIn("sys.dont_write_bytecode=True",text)

    def test_gui_admission_independent_of_s3_but_requires_mandatory_and_budget(self):
        from unittest.mock import patch
        env={o.REVIEW_FLAG:'1','PB_OPTIONAL_MANDATORY_OUTCOME':'success','PB_NATIVE_JOB_START_SECONDS':'10','PB_GUI_ONLY_CAP_SECONDS':'800'}
        with patch.dict(h.os.environ,env,clear=True),patch.object(h.host,'guard'),patch.object(h,'now',return_value=20):
            self.assertEqual(h.admit(),(10,20,800))
            h.os.environ['PB_OPTIONAL_MANDATORY_OUTCOME']='failure'
            with self.assertRaises(o.Held):h.admit()

    def test_cache_absent_fresh_signed_image_or_exact_existing_consume_never_invalid_fallback(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from scripts.b1_guest_suspend import signed_image_reuse as reuse
        with TemporaryDirectory() as d:
            root=Path(d);env={'RUNNER_TEMP':d,'PB_B1_SIGNED_IMAGE_REUSE_REVIEWED':'1'}
            with patch.dict(h.os.environ,env,clear=True),patch.object(reuse,'requested',return_value=True),patch.object(h.host,'authenticate_image',return_value=('a',1)) as fresh,patch.object(reuse,'consume',return_value=('b',2)) as consume:
                self.assertEqual(h.select_image(root),('a',1));fresh.assert_called_once();consume.assert_not_called()
                fresh.reset_mock();(root/reuse.CACHE).mkdir();self.assertEqual(h.select_image(root),('b',2));consume.assert_called_once();fresh.assert_not_called()
                consume.side_effect=reuse.Held('invalid');
                with self.assertRaises(o.StageHeld):h.select_image(root)
                fresh.assert_not_called();(root/(reuse.CACHE+'.pending')).mkdir()
                with self.assertRaises(o.Held):h.select_image(root)
                fresh.assert_not_called()

    def test_bad_mandatory_digest_prevents_image_acquisition(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as d,patch.object(h,'admit',return_value=(10,20,800)),patch.dict(h.os.environ,{'RUNNER_TEMP':d,'PB_OPTIONAL_PACKAGE_SHA':'bad'},clear=True),patch.object(h,'select_image') as image:
            with self.assertRaises(o.Held):h.main()
            image.assert_not_called()

    def test_fixed_stage_diagnostics_redact_private_exception_and_keep_nested_stage(self):
        def fail():raise ValueError('private path /unpublished/customer')
        with self.assertRaises(o.StageHeld) as error:o.at('bundle',lambda:o.at('bundle_solver',fail))
        self.assertEqual(error.exception.stage,'bundle_solver')
        row=o.held_projection(error.exception.stage);self.assertEqual(row,{'state':'held','stage':'bundle_solver','qualifies_product':False})
        self.assertNotIn('private',str(row));self.assertEqual(o.held_projection('private path')['stage'],'unknown')
        from unittest.mock import patch
        with patch.object(h,'admit',side_effect=ValueError('private')):
            with self.assertRaises(o.StageHeld) as e:h.main()
            self.assertEqual(e.exception.stage,'admission')
