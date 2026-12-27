"""Source-only admission and exact bounded hosted-reader supply checks."""
import os
from pathlib import Path
import subprocess
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
SCRIPTS=ROOT/"scripts/b1_guest_suspend"


class StockImageReaderSupply(TestCase):
    def test_unapproved_invocation_refuses_before_any_acquisition(self):
        helper=SCRIPTS/"supply_stock_image_readers.sh"
        for argv in ([],["unknown"],["gui"],["stock-only-preflight"]):
            result=subprocess.run(["bash",str(helper),*argv],cwd=ROOT,
                                  env={**os.environ,"GITHUB_ACTIONS":"false"},
                                  capture_output=True,timeout=5)
            self.assertNotEqual(result.returncode,0)
        for script in (helper,SCRIPTS/"run_gui_only_preview.sh"):
            subprocess.run(["bash","-n",str(script)],capture_output=True,check=True)

    def test_exact_gui_scope_and_budget_precedes_any_optional_supply(self):
        helper=(SCRIPTS/"supply_stock_image_readers.sh").read_text()
        self.assertLess(helper.index("host import guard"),helper.index("sudo apt-get"))
        self.assertIn('PB_OPTIONAL_MANDATORY_OUTCOME:-}" == success',helper)
        self.assertIn('PB_B1_GUI_OFFLINE_PROVISION_REVIEWED:-}" == 1',helper)
        gui=helper[helper.index("packages=()"):helper.index('if [[ "$mode" == stock-only-preflight ]]')]
        self.assertEqual(gui.count("packages+=("),3)
        for package in ("fdisk","e2fsprogs","util-linux"):
            self.assertIn(f"packages+=({package})",gui)
        for package in ("qemu-utils","ubuntu-cloudimage-keyring","product-brain"):
            self.assertNotIn(package,gui)
        self.assertIn('verified_bytes(p,n,h,0)',helper)
        self.assertIn('noble-security main universe',helper)
        self.assertIn('^0 upgraded,',helper)
        self.assertIn('^(Remv|Purg)',helper)
        self.assertIn('--no-remove --no-upgrade',helper)
        self.assertIn('install "${exact[@]}"',helper)
        self.assertIn('install -y --no-install-recommends --no-remove --no-upgrade "${exact[@]}"',helper)
        wrapper=(SCRIPTS/"run_gui_only_preview.sh").read_text()
        supply=wrapper.index("supply_stock_image_readers.sh gui")
        self.assertLess(wrapper.index('if ! { test -x /usr/sbin/sfdisk'),supply)
        self.assertLess(wrapper.index('if (( cap < 835 ))'),supply)
        self.assertIn('timeout --kill-after=3s 108s',wrapper[:supply])
        tail=wrapper[supply:]
        self.assertIn('cap=$((64*60-(now-start)-255))',tail)
        self.assertIn('if (( cap < 720 ))',tail)
        self.assertIn('stage":"tool_availability"',wrapper)
        self.assertLess(tail.index('if (( cap < 720 ))'),tail.index("gui_only_host.py"))
        workflow=(ROOT/".github/workflows/desktop-linux.yml").read_text()
        self.assertIn("supply_stock_image_readers.sh stock-only-preflight",workflow)
        self.assertIn("timeout-minutes: 64",workflow)
