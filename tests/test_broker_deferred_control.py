import unittest
from scripts.b1_guest_suspend import broker_deferred_control as control

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.request={'client':20,'sender':':1.2','serial':3,'device':4,'inode':5}
        self.ready={**self.request,'service':21,'receiver':':1.3'}
        self.final={**self.ready,'caller_terminal':True,'effect_count':1}
    def test_exact_chain(self):
        self.assertEqual(control.request_shape(self.request),self.request)
        self.assertEqual(control.ready_shape(self.ready,self.request),self.ready)
        self.assertEqual(control.final_shape(self.final,self.ready),self.final)
    def test_wrong_identity_duplicate_effect_held(self):
        for change in ({'inode':6},{'serial':4},{'service':20},{'receiver':':1.2'}):
            with self.assertRaises(control.stock.Held):control.ready_shape({**self.ready,**change},self.request)
        for change in ({'caller_terminal':False},{'effect_count':2},{'effect_count':True},{'client':22},{'extra':True}):
            with self.assertRaises(control.stock.Held):control.final_shape({**self.final,**change},self.ready)
