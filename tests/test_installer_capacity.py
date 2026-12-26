"""Capacity guard on actual DEB control bytes and explicitly simulated df output.

No global package database, filesystem filling, privilege escalation or mount.
The full hosted rehearsal independently uses the exact packaged script and a
real bounded filesystem with a disposable dpkg root.
"""
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"desktop/src-tauri/linux/preinst.sh"
spec=importlib.util.spec_from_file_location("install_rehearsal",ROOT/"scripts/rehearse_linux_install.py")
rehearsal=importlib.util.module_from_spec(spec)
spec.loader.exec_module(rehearsal)


class InstallerCapacity(unittest.TestCase):
    def setUp(self):
        self.folder=TemporaryDirectory(prefix="pb-capacity-")
        self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)/"install root"
        for name in ("usr/bin","usr/lib/ProductBrain","usr/share","var/lib/dpkg"):
            (self.root/name).mkdir(parents=True)
        self.workspace=Path(self.folder.name)/"workspace.sqlite3"
        self.workspace.write_bytes(b"preserved disposable content")
        self.before=self.workspace.read_bytes()
        self.fake_df=Path(self.folder.name)/"controlled-df"
        self.fake_df.write_text("""#!/bin/sh
set -eu
for target do :; done
case "$target" in
  */usr/bin) result="${PB_TEST_DF_BIN:-655360}";;
  */usr/lib/ProductBrain) result="${PB_TEST_DF_LIB:-655360}";;
  */usr/share) result="${PB_TEST_DF_SHARE:-655360}";;
  */var/lib/dpkg) result="${PB_TEST_DF_METADATA:-32768}";;
  *) result="${PB_TEST_DF_BIN:-655360}";;
esac
case "$result" in FAIL) exit 3;; esac
printf 'Avail\\n%s\\n' "$result"
""")
        self.fake_df.chmod(0o700)
        # Alter only this private test copy, never the actual shipped script.
        self.controlled=Path(self.folder.name)/"simulated-preinst.sh"
        source=SCRIPT.read_text()
        self.assertEqual(source.count("/usr/bin/df"),1)
        self.controlled.write_text(source.replace("/usr/bin/df",str(self.fake_df)))

    def run_guard(self,mode="install",**values):
        result=subprocess.run(["/bin/sh",str(self.controlled),mode],env={**os.environ,"DPKG_ROOT":str(self.root),**values},
                              capture_output=True,text=True,timeout=5)
        self.assertEqual(self.workspace.read_bytes(),self.before)
        self.assertEqual(list(self.root.rglob("*.sqlite3")),[])
        return result

    def test_qualified_exact_thresholds_and_upgrade(self):
        self.assertEqual(self.run_guard().returncode,0)
        self.assertEqual(self.run_guard("upgrade").returncode,0)

    def test_low_space_each_destination_denied_before_writes(self):
        for field,available in (("BIN","655359"),("LIB","655359"),("SHARE","655359"),("METADATA","32767")):
            with self.subTest(field=field):
                denied=self.run_guard("upgrade",**{"PB_TEST_DF_"+field:available})
                self.assertEqual(denied.returncode,1)
                self.assertIn("insufficient free space",denied.stderr)

    def test_zero_invalid_and_failed_space_read_fail_closed(self):
        for value in ("0","-1","unknown","FAIL","655360\n1"):
            with self.subTest(value=value):
                denied=self.run_guard(PB_TEST_DF_BIN=value)
                self.assertEqual(denied.returncode,1)
                self.assertIn("ProductBrain installer withheld",denied.stderr)

    def test_abort_callback_not_blocked_by_low_disk(self):
        self.assertEqual(self.run_guard("abort-upgrade",PB_TEST_DF_BIN="0").returncode,0)

    def test_actual_preinst_reads_existing_target_capacity_only(self):
        # Actual df on the owned disposable target. No host mutation.
        available=subprocess.check_output(["/usr/bin/df","-k","--output=avail","--",str(self.root)],text=True)
        expected=int(available.splitlines()[1])>=655360
        result=subprocess.run(["/bin/sh",str(SCRIPT),"install"],env={**os.environ,"DPKG_ROOT":str(self.root)},
                              capture_output=True,text=True,timeout=5)
        self.assertEqual(result.returncode,0 if expected else 1)
        self.assertEqual(self.workspace.read_bytes(),self.before)

    @unittest.skipUnless(shutil.which("dpkg-deb"),"Debian inert package envelope")
    def test_bundled_exact_preinst_and_payload_bound(self):
        config=json.loads((ROOT/"desktop/src-tauri/tauri.conf.json").read_text())
        self.assertEqual(ROOT/"desktop/src-tauri"/config["bundle"]["linux"]["deb"]["preInstallScript"],SCRIPT)
        payload=Path(self.folder.name)/"deb-layout"
        (payload/"DEBIAN").mkdir(parents=True)
        (payload/"DEBIAN/control").write_text("Package: product-brain\nVersion: 0.0.3\nArchitecture: amd64\nMaintainer: ProductBrain Test <test@example.invalid>\nDescription: Inert qualification fixture\n")
        shutil.copy2(SCRIPT,payload/"DEBIAN/preinst")
        (payload/"usr/bin").mkdir(parents=True)
        (payload/"usr/bin/productbrain").write_bytes(b"inert fixture")
        package=Path(self.folder.name)/"fixture.deb"
        def pack():
            subprocess.run(["dpkg-deb","--root-owner-group","-b",str(payload),str(package)],check=True,capture_output=True,timeout=15)
            return subprocess.check_output(["dpkg-deb","-c",str(package)],text=True,timeout=15)
        listing=pack()
        rehearsal.qualify_packaged_capacity_guard(package,listing)
        (payload/"usr/lib/ProductBrain").mkdir(parents=True)
        (payload/"usr/lib/ProductBrain/engine").write_bytes(b"inert qualified resource")
        qualified_listing=pack()
        rehearsal.qualify_packaged_capacity_guard(package,qualified_listing)
        # The exact same real archive is listed without "./" on newer
        # Ubuntu dpkg-deb. Keep the tested root and payload identical.
        def display_without_dot(listing):
            rows=[]
            for line in listing.splitlines():
                parts=line.split(maxsplit=5)
                if parts[0].startswith("-"):
                    parts[5]=parts[5].removeprefix("./")
                rows.append(" ".join(parts))
            return "\n".join(rows)
        rehearsal.qualify_packaged_capacity_guard(package,display_without_dot(qualified_listing))
        for invalid in ("/usr/lib/ProductBrain/engine", "usr/lib/ProductBrain/../OtherProduct/engine",
                        "usr/lib/ProductBrain/./engine", "usr/lib/ProductBrain//engine"):
            changed=display_without_dot(qualified_listing).replace("usr/lib/ProductBrain/engine",invalid)
            with self.assertRaisesRegex(AssertionError,"outside pre-install checked roots"):
                rehearsal.qualify_packaged_capacity_guard(package,changed)
        (payload/"usr/lib/OtherProduct").mkdir(parents=True)
        unexpected=payload/"usr/lib/OtherProduct/unqualified"
        unexpected.write_bytes(b"inert unqualified resource")
        unqualified_listing=pack()
        for listing in (unqualified_listing,display_without_dot(unqualified_listing)):
            with self.assertRaisesRegex(AssertionError,"outside pre-install checked roots"):
                rehearsal.qualify_packaged_capacity_guard(package,listing)
        unexpected.unlink()
        (payload/"DEBIAN/preinst").write_text("#!/bin/sh\nexit 0\n")
        with self.assertRaisesRegex(AssertionError,"exact capacity guard"):
            rehearsal.qualify_packaged_capacity_guard(package,pack())

    def test_missing_adapter_proof_only_is_collected_not_accepted(self):
        proof=Path(self.folder.name)/"missing-proof"
        argv=["known adapter",str(proof)]
        with patch.object(rehearsal.subprocess,"run") as call:
            with patch("builtins.print") as diagnostic:
                self.assertFalse(rehearsal.run_required_adapter_revert(proof,argv));call.assert_not_called()
                diagnostic.assert_called_once_with("FAIL: Required ordinary draft-adapter proof was not staged.",flush=True)
            # A broken link (or any other present invalid input) is not
            # considered absent; the exact verifier rejects it.
            proof.symlink_to(proof.with_name("absent"))
            call.side_effect=subprocess.CalledProcessError(1,argv)
            with self.assertRaises(subprocess.CalledProcessError):rehearsal.run_required_adapter_revert(proof,argv)
            call.assert_called_once_with(argv,check=True,timeout=60)
        proof.unlink();proof.mkdir()
        with patch.object(rehearsal.subprocess,"run") as call:
            self.assertTrue(rehearsal.run_required_adapter_revert(proof,argv));call.assert_called_once_with(argv,check=True,timeout=60)
        installer=(ROOT/"scripts/rehearse_linux_install.py").read_text()
        wrapper=(ROOT/"scripts/verify_desktop_linux.sh").read_text()
        self.assertIn("return 23 if missing_adapter_proof else 0",installer)
        self.assertIn('return "$installer_result"',wrapper)
        self.assertIn('! grep -qx PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS',wrapper)
        self.assertIn('grep -qx PRODUCTBRAIN_INSTALLED_LOW_DISK_WORKSPACE_PRESERVED_PASS',wrapper)

    def test_exact_dpkg_preinst_denial_wording_versions_not_generic_failure(self):
        pattern=re.compile(rehearsal.DPKG_PREINST_DENIAL_PATTERN,re.MULTILINE)
        for phrase in ("pre-installation script subprocess returned error exit status 1",
                       "preinst maintainer script subprocess failed with exit status 1"):
            self.assertRegex("dpkg: error processing archive\n new product-brain package "+phrase+"\n",pattern)
        for irrelevant in ("postinst maintainer script subprocess failed with exit status 1",
                           "preinst maintainer script subprocess failed with exit status 2",
                           "preinst maintainer script subprocess failed with exit status 10"):
            self.assertNotRegex(" new product-brain package "+irrelevant+"\n",pattern)
        self.assertNotRegex(" new unrelated package preinst maintainer script subprocess failed with exit status 1\n",pattern)

    @unittest.skipUnless(shutil.which("dpkg") and shutil.which("dpkg-deb"),"isolated rootless Debian tooling")
    def test_dpkg_low_capacity_controlled_fixture_refuses_before_unpack(self):
        # Actual dpkg preinst callback on a disposable package and package
        # root; only df response is controlled in this test copy. No sudo.
        payload=Path(self.folder.name)/"low-layout"
        (payload/"DEBIAN").mkdir(parents=True)
        (payload/"DEBIAN/control").write_text("Package: product-brain\nVersion: 0.0.3\nArchitecture: amd64\nMaintainer: ProductBrain Test <test@example.invalid>\nDescription: Inert capacity fixture\n")
        shutil.copy2(self.controlled,payload/"DEBIAN/preinst")
        (payload/"DEBIAN/preinst").chmod(0o755)
        (payload/"usr/bin").mkdir(parents=True)
        (payload/"usr/bin/productbrain").write_bytes(b"inert fixture")
        package=Path(self.folder.name)/"controlled-capacity.deb"
        subprocess.run(["dpkg-deb","--root-owner-group","-b",str(payload),str(package)],check=True,capture_output=True,timeout=10)
        status=self.root/"var/lib/dpkg/status"
        status.touch()
        denied=subprocess.run(["dpkg","--force-not-root","--force-script-chrootless","--root="+str(self.root),
                              "--log="+str(self.root/"var/lib/dpkg/dpkg.log"),"--unpack",str(package)],
                             env={**os.environ,"LC_ALL":"C","PB_TEST_DF_BIN":"0"},capture_output=True,text=True,timeout=10)
        self.assertNotEqual(denied.returncode,0)
        self.assertIn("ProductBrain installer withheld: insufficient free space.",denied.stderr)
        self.assertRegex(denied.stderr,re.compile(rehearsal.DPKG_PREINST_DENIAL_PATTERN,re.MULTILINE))
        self.assertFalse((self.root/"usr/bin/productbrain").exists())
        self.assertNotIn("Status: install ok unpacked",status.read_text())
        self.assertEqual(self.workspace.read_bytes(),self.before)
