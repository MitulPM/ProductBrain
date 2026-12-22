"""The native retry remains tied to the original field, file and active window."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_ordinary_gui import accept_legacy_location, Failed


class Native:
    def __init__(self):
        self.keys=[]
    def key(self,key):
        self.keys.append(key)


class LegacyPickerAcceptance(unittest.TestCase):
    def run_scenario(self,targets,*,returned=False,racing=False,error=False):
        native=Native()
        states=iter(targets)
        def target():
            return next(states)
        def finished():
            return True if returned or racing else None
        def wait(predicate,reason,seconds):
            self.assertEqual(seconds,3)
            if not returned:
                raise Failed(reason)
            self.assertIs(predicate(),True)
        if error:
            with self.assertRaises(Failed):
                accept_legacy_location(native,target,finished,wait)
        else:
            accept_legacy_location(native,target,finished,wait)
        return native.keys

    def test_first_return_closes_no_second_input(self):
        self.assertEqual(self.run_scenario([True],returned=True),["Return"])

    def test_exact_same_target_only_one_retry(self):
        self.assertEqual(self.run_scenario([True,True]),["Return","Return"])

    def test_completion_racing_timeout_needs_no_input(self):
        self.assertEqual(self.run_scenario([True],racing=True),["Return"])

    def test_initial_wrong_target_no_input(self):
        self.assertEqual(self.run_scenario([False],error=True),[])

    def test_changed_focus_file_or_dialog_blocks_retry(self):
        self.assertEqual(self.run_scenario([True,False],error=True),["Return"])


if __name__=="__main__":
    unittest.main()
