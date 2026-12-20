import importlib.util
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

spec = importlib.util.spec_from_file_location("distribution",
    Path(__file__).resolve().parents[1] / "scripts/preflight_desktop_distribution.py")
dist = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dist)


@unittest.skipUnless(shutil.which("dpkg-deb"),"requires dpkg-deb for the disposable DEB fixture")
class DistributionPreflight(unittest.TestCase):
    def setUp(self):
        self.work=TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root=Path(self.work.name)
        self.fixture=self.root/"layout"
        (self.fixture/"DEBIAN").mkdir(parents=True)

    def build(self, *, architecture="amd64", machine=62, webview=True, missing=False, link=False):
        control=(f"Package: product-brain\nVersion: 0.0.3\nArchitecture: {architecture}\n"
                 "Maintainer: ProductBrain Test <test@example.invalid>\nDescription: Inert layout fixture\n")
        if webview:
            control += "Depends: libgtk-3-0, libwebkit2gtk-4.1-0 (>= 2.40)\n"
        (self.fixture/"DEBIAN/control").write_text(control)
        def add(relative, data, mode=0o644):
            path=self.fixture/relative
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
            return path
        # Minimal ELF identification bytes are inert, never executed by this test.
        head=b"\x7fELF\x02\x01\x01"+bytes(11)
        app=add("usr/bin/productbrain",head+(62).to_bytes(2,"little"),0o755)
        if link:
            engine=self.fixture/"usr/lib/ProductBrain/engine/productbrain-engine"
            engine.parent.mkdir(parents=True)
            engine.symlink_to(app)
        else:
            add("usr/lib/ProductBrain/engine/productbrain-engine",head+machine.to_bytes(2,"little"),0o755)
        add("usr/share/applications/ProductBrain.desktop",b"[Desktop Entry]\nExec=productbrain\n")
        for name in ("README.txt","ProductBrain-Apache-2.0.txt","DejaVu.txt","Geist-OFL.txt","Newsreader-OFL.txt"):
            if not missing or name!="Geist-OFL.txt":
                add("usr/lib/ProductBrain/notices/"+name,b"Disposal fixture only")
        bundle=self.root/"fixture.deb"
        subprocess.run(["dpkg-deb","--root-owner-group","-b",self.fixture,bundle],
                       check=True,capture_output=True,timeout=10)
        return bundle

    def test_valid_static_envelope_never_qualifies_or_offers_download(self):
        bundle=self.build()
        known=dist.checksum(bundle)
        proof=dist.inspect("linux-x64",bundle,known)
        self.assertEqual(proof["package_sha256"],known)
        self.assertEqual(proof["result"],"internal-static-preflight-only")
        self.assertEqual(proof["signature"],"not-verified")
        self.assertEqual(proof["offline_launch"],"not-run")
        self.assertFalse(proof["offer_download"])
        self.assertEqual(known,dist.checksum(bundle))

    def test_wrong_checksum_withholds(self):
        with self.assertRaisesRegex(dist.HoldCandidate,"checksum differs"):
            dist.inspect("linux-x64",self.build(),"0"*64)

    def test_wrong_package_arch_withholds(self):
        bundle=self.build(architecture="arm64")
        with self.assertRaisesRegex(dist.HoldCandidate,"not amd64"):
            dist.inspect("linux-x64",bundle,dist.checksum(bundle))

    def test_wrong_sidecar_arch_withholds(self):
        bundle=self.build(machine=183)
        with self.assertRaisesRegex(dist.HoldCandidate,"not Linux x86-64"):
            dist.inspect("linux-x64",bundle,dist.checksum(bundle))

    def test_missing_webview_dependency_withholds(self):
        bundle=self.build(webview=False)
        with self.assertRaisesRegex(dist.HoldCandidate,"WebKitGTK"):
            dist.inspect("linux-x64",bundle,dist.checksum(bundle))

    def test_missing_font_notice_withholds(self):
        bundle=self.build(missing=True)
        with self.assertRaisesRegex(dist.HoldCandidate,"font notices"):
            dist.inspect("linux-x64",bundle,dist.checksum(bundle))

    def test_link_sidecar_withholds(self):
        bundle=self.build(link=True)
        with self.assertRaisesRegex(dist.HoldCandidate,"Missing executable"):
            dist.inspect("linux-x64",bundle,dist.checksum(bundle))


class MatrixHold(unittest.TestCase):
    def test_other_targets_withheld_before_touching_file(self):
        for target in ("windows-x64","macos-arm64"):
            with self.subTest(target=target), self.assertRaisesRegex(dist.HoldCandidate,"target is withheld"):
                dist.inspect(target,None,None)
