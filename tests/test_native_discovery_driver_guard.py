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

    def test_a_focus_change_after_typing_fails_before_acceptance(self):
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
            self.assertEqual(typed,[str(path)])

    def test_exact_root_is_one_guarded_type_call(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            def seat(*args):
                return "" if args[0]=="type" else {"getwindowpid":"30",
                    "getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                picker=DiscoveryPicker(process,"9",path)
                picker.type_root(lambda:True)
                typed=[c.args for c in x.call_args_list if c.args[0]=="type"]
                self.assertEqual(typed,[("type","--clearmodifiers","--delay","18","--",str(path))])

    def test_lost_field_before_typing_blocks_all_input(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(mock.Mock(side_effect=[True,False]))
                self.assertFalse(any(c.args[0]=="type" for c in x.call_args_list))

    def test_only_exact_root_and_single_separator_are_accepted(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                self.assertTrue(picker.location_matches(str(path)))
                self.assertTrue(picker.location_matches(str(path)+"/"))
                for alternative in (str(path)+"//", str(path)+"/.", str(path)+"/../"+path.name,
                                    str(path)+" ", str(path.parent), path.name):
                    self.assertFalse(picker.location_matches(alternative))

    def test_replaced_root_identity_or_symlink_is_denied(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                moved=path.with_name("Original")
                path.rename(moved)
                path.mkdir()
                self.assertFalse(picker.location_matches(str(path)+"/"))
                path.rmdir()
                path.symlink_to(moved,target_is_directory=True)
                with self.assertRaises(Failed):
                    picker.location_matches(str(path)+"/")
