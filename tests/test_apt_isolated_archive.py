"""Disposable local checks only; no apt network or real source mutations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,mock
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import qualify_linux_apt_isolated_archive as archive

KEY=archive.KEY
INPUT=(b"Types: deb\nURIs: mirror+file:/private/archive.txt\n"
       b"Suites: noble noble-updates noble-backports\nComponents: main restricted universe\nSigned-By: "+KEY+b"\n\n"
       b"Types: deb\nURIs: mirror+file:/private/security.txt\nSuites: noble-security\n"
       b"Components: main restricted\nArchitectures: amd64\nSigned-By: "+KEY+b"\n")
OTHER=b"deb [signed-by=/private/custom.gpg] https://private.invalid/foo noble main\n"
UPDATE=(b"Get:1 https://archive.ubuntu.com/ubuntu noble InRelease [256 kB]\n"
        b"Get:2 https://security.ubuntu.com/ubuntu noble-security InRelease [256 kB]\n")
DOWNLOAD=b"Get:1 https://archive.ubuntu.com/ubuntu noble/main amd64 libxdo-dev amd64 1.2 [10 kB]\n"


class IsolatedArchiveTests(TestCase):
    def test_exact_source_policy_projection_and_redaction(self):
        result,summary=archive.controlled_sources([(True,INPUT),(False,OTHER)])
        self.assertEqual(summary["official_entries"],2)
        self.assertEqual(summary["ignored_entries"],1)
        self.assertIn(b"Suites: noble noble-updates noble-backports\nComponents: main restricted universe",result)
        self.assertIn(b"Suites: noble-security\nComponents: main restricted",result)
        self.assertIn(b"Architectures: amd64",result)
        self.assertEqual(result.count(b"Signed-By: "+KEY),2)
        self.assertIn(b"https://archive.ubuntu.com/ubuntu/",result)
        self.assertIn(b"https://security.ubuntu.com/ubuntu/",result)
        for secret in (b"private",b"mirror+file",b"custom.gpg",b"opaque"):
            self.assertNotIn(secret,result)
            self.assertNotIn(secret.decode(),str(summary))

    def test_incompatible_fields_components_suites_signing_and_duplicates_refused(self):
        variants=(INPUT.replace(b"Components: main restricted universe",b"Components: main secret"),
                  INPUT.replace(b"Suites: noble-security",b"Suites: other"),
                  INPUT.replace(b"Suites: noble-security",b"Suites: noble noble-security"),
                  INPUT.replace(KEY,b"/private/unknown.gpg"),
                  INPUT.replace(b"Architectures: amd64",b"Architectures: arm64"),
                  INPUT.replace(b"Architectures: amd64",b"Trusted: yes"),
                  INPUT.replace(b"Architectures: amd64",b"Check-Valid-Until: no"),
                  INPUT.replace(b"Architectures: amd64",b"Pin: unknown"))
        for data in variants:
            with self.subTest(data=data[-80:]),self.assertRaises(ValueError):
                archive.controlled_sources([(True,data)])

    def test_private_paths_and_secure_options(self):
        root=Path("/var/tmp/disposable-archive")
        options=archive.apt_options(root)
        for field,location in (("Dir::Etc::sourcelist","ubuntu.sources"),("Dir::Etc::sourceparts","empty-sourceparts"),
                               ("Dir::State::lists","lists"),("Dir::Cache::archives","archives"),
                               ("Dir::Cache::pkgcache","pkgcache.bin"),("Dir::Cache::srcpkgcache","srcpkgcache.bin")):
            self.assertIn(f"{field}={root/location}",options)
        self.assertIn("APT::Get::AllowUnauthenticated=false",options)
        self.assertIn("Acquire::Check-Valid-Until=true",options)
        self.assertFalse(any("preferences" in o or "dpkg/status" in o for o in options))

    def test_never_install_without_fresh_archive_security_and_packages(self):
        for update,download,write_archive,code,expected in (
                (UPDATE,DOWNLOAD,True,0,True),
                (UPDATE,DOWNLOAD,False,0,False),
                (UPDATE,b"",True,0,False),
                (UPDATE.splitlines()[0],DOWNLOAD,True,0,False),
                (UPDATE,DOWNLOAD,True,100,False)):
            with self.subTest(update=bool(update),download=bool(download),write_archive=write_archive,code=code):
                temp=TemporaryDirectory()
                root=Path(temp.name)
                calls=[]
                def fake_capture(args):
                    calls.append(args)
                    if "update" in args:
                        return 0,update
                    if "--download-only" in args:
                        if write_archive:
                            (root/"archives"/"fixture.deb").write_bytes(b"disposable")
                        return code,download
                    if "--no-download" in args:
                        return 0,b""
                    raise AssertionError("Unexpected command.")
                with mock.patch.object(archive.tempfile,"TemporaryDirectory",return_value=temp), \
                     mock.patch.object(archive,"capture",side_effect=fake_capture), \
                     mock.patch.object(archive.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=b"ii ")):
                    result=archive.qualify(b"disposable source")
                self.assertEqual(result,expected)
                self.assertFalse(root.exists(),"Private state was not cleaned up")
                installs=[args for args in calls if "--no-download" in args]
                self.assertEqual(bool(installs),expected)
                prefix=["/usr/bin/apt-get",*archive.apt_options(root)]
                self.assertEqual(calls[0][3:-1],prefix)
                self.assertEqual(calls[1][3:3+len(prefix)],prefix)
                if expected:
                    self.assertEqual(installs[0][:len(prefix)],prefix)
