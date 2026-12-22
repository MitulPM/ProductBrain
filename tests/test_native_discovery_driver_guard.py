"""Unit guards only; does not stand in for installed native GTK."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_ordinary_gui import DiscoveryPicker, Failed, PICKER_TITLE


class NativePickerGuards(TestCase):
    def test_unverified_focus_or_window_blocks_all_text(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            def trusted(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=trusted) as input:
                picker=DiscoveryPicker(process,"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(lambda:None)
                self.assertFalse(any(call.args[0]=="type" for call in input.call_args_list))
            def wrong(*args):
                return "Different window" if args[0]=="getwindowname" else trusted(*args)
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=wrong) as input:
                with self.assertRaises(Failed):
                    DiscoveryPicker(process,"9",path)
                self.assertFalse(any(call.args[0]=="type" for call in input.call_args_list))

    def test_a_focus_change_blocks_remaining_path_characters(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()
            typed=[]
            def seat(*args):
                if args[0]=="type":
                    typed.append(args[-1])
                    return ""
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9" if not typed else "20"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(lambda:True)
            self.assertEqual(typed,[str(path)[0]])
