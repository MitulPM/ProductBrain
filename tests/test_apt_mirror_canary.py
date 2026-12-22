"""Disposable local guards only: no apt acquisition or source mutation."""
import subprocess
import sys
from pathlib import Path
from unittest import TestCase, mock
from tempfile import TemporaryDirectory
from contextlib import redirect_stderr
from io import StringIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from rewrite_linux_apt_mirror import rewrite_content, planned_changes, plan_inventory, inventory

KEY = b"/usr/share/keyrings/ubuntu-archive-keyring.gpg"
AZURE = b"http://azure.archive.ubuntu.com/ubuntu/"
OFFICIAL = b"http://archive.ubuntu.com/ubuntu/"
EXAMPLE = (b"Types: deb\nURIs: "+AZURE+b"\nSuites: noble noble-updates noble-backports\nComponents: main universe\n"
           b"Signed-By: "+KEY+b"\n\nTypes: deb\nURIs: http://security.ubuntu.com/ubuntu/\n"
           b"Suites: noble-security\nSigned-By: "+KEY+b"\n# "+AZURE+b"\n")


class AptCanaryGuards(TestCase):
    def run_shell(self, body):
        return subprocess.run(["bash", "-c", 'source "$1"; shift; '+body,
                              "_", str(ROOT/"scripts/qualify_linux_apt_mirror.sh")],
                              text=True,capture_output=True,check=False)

    def test_exact_azure_uri_only_and_preserve_security_signatures(self):
        self.assertEqual(rewrite_content(EXAMPLE,deb822=True),EXAMPLE.replace(b"URIs: "+AZURE,b"URIs: "+OFFICIAL))
        classic=b"deb [signed-by="+KEY+b"] "+AZURE+b" noble main # "+AZURE+b"\n"
        self.assertEqual(rewrite_content(classic,deb822=False),classic.replace(b"] "+AZURE,b"] "+OFFICIAL))
        self.assertEqual(rewrite_content(EXAMPLE.replace(AZURE,b"http://azure.archive.ubuntu.com.invalid/ubuntu/"),deb822=True),
                         EXAMPLE.replace(AZURE,b"http://azure.archive.ubuntu.com.invalid/ubuntu/"))

    def test_incompatible_signing_and_trust_overrides_denied(self):
        for source in (EXAMPLE.replace(KEY,b"/tmp/other.gpg"),EXAMPLE.replace(b"Types: deb\n",b"Trusted: yes\nTypes: deb\n"),
                       EXAMPLE.replace(b"Types: deb\n",b"Check-Valid-Until: no\nTypes: deb\n"),
                       EXAMPLE.replace(b"Signed-By: "+KEY,b"Unrelated: value")):
            with self.assertRaises(ValueError):
                rewrite_content(source,deb822=True)
        with self.assertRaises(ValueError):
            planned_changes(())

    def test_primary_skip_and_failure_gate(self):
        for primary,expected,code in (("75","fallback\ninstall",0),("1","",1),("0","",1)):
            with self.subTest(primary=primary):
                r=self.run_shell(f'primary_acquisition() {{ return {primary}; }}; '
                    'rewrite_mirror() { echo rewritten; }; fallback_download() { echo fallback; }; '
                    'install_prerequisites() { echo install; }; run_acquisition --controlled-primary-unavailable')
                observed="\n".join(x for x in r.stdout.splitlines() if x in ("rewrite","fallback","install"))
                self.assertEqual(observed,expected)
                self.assertEqual(r.returncode,code)

    def test_no_install_after_rewrite_or_download_failure(self):
        for rewrite,download in ((1,0),(0,1)):
            r=self.run_shell(f'primary_acquisition() {{ return 75; }}; rewrite_mirror() {{ echo rewritten; return {rewrite}; }}; '
                             f'fallback_download() {{ return {download}; }}; install_prerequisites() {{ echo UNSAFE; }}; '
                             'run_acquisition --controlled-primary-unavailable')
            self.assertNotIn("UNSAFE",r.stdout)
            self.assertNotIn("FALLBACK_INSTALL_PASS",r.stdout)
            self.assertNotEqual(r.returncode,0)

    def test_configured_archive_is_distinct_and_never_claims_fallback(self):
        r=self.run_shell('primary_acquisition() { return 75; }; rewrite_mirror() { echo configured; }; '
                         'fallback_download() { :; }; install_prerequisites() { :; }; run_acquisition --controlled-primary-unavailable')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn("PRODUCTBRAIN_APT_SIGNED_CONFIGURED_ARCHIVE_INSTALL_PASS",r.stdout)
        self.assertNotIn("PRODUCTBRAIN_APT_SIGNED_OFFICIAL_FALLBACK_INSTALL_PASS",r.stdout)

    def test_category_only_inventory_and_no_rewrite_configured_archive(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"ubuntu.sources"
            source=EXAMPLE.replace(AZURE,OFFICIAL)+b"\nTypes: deb\nURIs: https://opaque.invalid/private\nSuites: secret-suite\nSigned-By: "+KEY+b"\n"
            path.write_bytes(source)
            # The test tmpfile is disposable and local; emulate runner root
            # identity without chmod/chown or touching real apt configuration.
            real_stat=path.lstat()
            root_stat=mock.Mock(st_mode=real_stat.st_mode,st_uid=0,st_nlink=1,st_size=real_stat.st_size)
            with mock.patch.object(Path,"lstat",return_value=root_stat),redirect_stderr(StringIO()) as report:
                mode,changes=plan_inventory((path,),rewrite_paths=(path,))
            self.assertEqual((mode,changes),("configured",[]))
            self.assertEqual(path.read_bytes(),source)
            self.assertIn("archive_signed_noble=1",report.getvalue())
            self.assertIn("other=1",report.getvalue())
            self.assertNotIn("opaque.invalid",report.getvalue())
            self.assertNotIn("secret-suite",report.getvalue())
            with mock.patch.object(Path,"lstat",return_value=root_stat),redirect_stderr(StringIO()):
                path.write_bytes(EXAMPLE)
                mode,changes=plan_inventory((path,),rewrite_paths=(path,))
                self.assertEqual(mode,"rewritten")
                self.assertEqual(changes[0][2],EXAMPLE.replace(b"URIs: "+AZURE,b"URIs: "+OFFICIAL))
                with self.assertRaises(ValueError):
                    plan_inventory((path,),rewrite_paths=())
                path.write_bytes(EXAMPLE.replace(AZURE,OFFICIAL).replace(KEY,b"/unknown.gpg"))
                with self.assertRaises(ValueError):
                    plan_inventory((path,),rewrite_paths=(path,))

    def test_fallback_requires_actual_metadata_and_packages_not_cache_or_other_host(self):
        meta="Get:1 http://archive.ubuntu.com/ubuntu noble InRelease [256 kB]"
        package="Get:2 http://archive.ubuntu.com/ubuntu noble/main amd64 libxdo-dev amd64 1.2-1 [10 kB]"
        metadata_only="Get:3 http://archive.ubuntu.com/ubuntu noble/main amd64 Packages [2 MB]"
        for lines,code in (((meta,package),0),((meta,metadata_only),1),
                          ((meta,package.replace("archive.ubuntu.com","security.ubuntu.com")),1),((),1)):
            r=self.run_shell('download_prerequisites() { '+''.join("echo '"+x+"'; " for x in lines)+'return 0; }; fallback_download')
            self.assertEqual(r.returncode,code,r.stdout+r.stderr)
