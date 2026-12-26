"""No-op startup contract: only exercise a fresh private disposable registry."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.smoke_linux_ordinary_gui import Failed, autostart_sentinel


class NativeAutostartAbsenceTests(TestCase):
    def test_disposable_registry_rejects_added_removed_or_modified_registration(self):
        for mutation in ("added","deleted","content","mode","replaced"):
            with self.subTest(mutation=mutation), TemporaryDirectory() as folder:
                root=Path(folder);config=root/"config";config.mkdir()
                with patch.dict(os.environ,{"XDG_CONFIG_HOME":str(config)}):
                    verify=autostart_sentinel(root);verify()
                    startup=config/"autostart";sentinel=startup/"unrelated-disposable.desktop"
                    if mutation=="added":(startup/"productbrain.desktop").write_text("unexpected")
                    elif mutation=="deleted":sentinel.unlink()
                    elif mutation=="content":sentinel.write_text("changed")
                    elif mutation=="mode":sentinel.chmod(0o644)
                    else:
                        preserved=sentinel.read_bytes();sentinel.rename(root/"old")
                        sentinel.write_bytes(preserved);sentinel.chmod(0o600)
                    with self.assertRaises((Failed,OSError)):verify()

    def test_refuses_nonprivate_destination_or_existing_registry(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);config=root/"config";config.mkdir();other=root/"other";other.mkdir()
            with patch.dict(os.environ,{"XDG_CONFIG_HOME":str(other)}):
                with self.assertRaises(Failed):autostart_sentinel(root)
            self.assertFalse((other/"autostart").exists())
            startup=config/"autostart";startup.mkdir();sentinel=startup/"existing.desktop";sentinel.write_bytes(b"untouched")
            with patch.dict(os.environ,{"XDG_CONFIG_HOME":str(config)}):
                with self.assertRaises(Failed):autostart_sentinel(root)
            self.assertEqual({p.name:p.read_bytes() for p in startup.iterdir()},{"existing.desktop":b"untouched"})

    def test_exact_native_marker_required_in_both_ordinary_lanes(self):
        root=Path(__file__).resolve().parents[1]
        shell=(root/"scripts/verify_desktop_linux.sh").read_text()
        marker="PRODUCTBRAIN_ORDINARY_AUTOSTART_ABSENT_PASS"
        for log in ("ordinary-baseline.log","ordinary-sample.log"):
            self.assertIn(f'grep -qx {marker} "$1/{log}"',shell)
        import json
        self.assertEqual(json.loads((root/"scripts/smoke_linux_marker_registry.json").read_text())["literal_markers"].count(marker),1)
