import unittest
from engine.python.host_case_view_replay import replay

class PassiveHostReplay(unittest.TestCase):
    def test_fixture_emits_only_expected_fixed_proof(self):
        result=replay()
        self.assertEqual(result.pop("state"),"host_case_view_replay")
        self.assertEqual(len(result),11)
        self.assertTrue(all(value is True for value in result.values()))
