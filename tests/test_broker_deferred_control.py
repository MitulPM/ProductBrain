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

class DeferredProjectionTests(unittest.TestCase):
    def test_exact_receipt_and_no_truthy_or_duplicate(self):
        import json
        from scripts.b1_guest_suspend import guest
        row=guest.DEFERRED_EXPECTED
        raw=json.dumps(row).encode()
        self.assertTrue(guest.deferred_projection(raw,0));self.assertFalse(guest.deferred_projection(raw,1))
        for edited in ({**row,'one_request':1},{**row,'qualifies_product':True},{**row,'raw':'secret'},{**row,'caller_terminal_before_effect':False}):
            self.assertFalse(guest.deferred_projection(json.dumps(edited).encode(),0))
        self.assertFalse(guest.deferred_projection(raw.replace(b'"one_request": true',b'"one_request": true, "one_request": true'),0))
    def test_exact_terminal_eof_prior_controls_and_duplicate_refusal(self):
        import socket
        from scripts.b1_guest_suspend import host
        def observed(data):
            a,b=socket.socketpair();trace=host.BootTrace(a)
            try:b.sendall(data);b.close();trace.reader.join(1);return host.deferred_result(trace,True),host.deferred_result(trace,False)
            finally:trace.close()
        good=b'PB_B1_BOOT DEFERRED_CONTROL_PASS\n'
        self.assertEqual(observed(good),(('private_deferred_stock_control_observed','none'),('held','unknown')))
        self.assertEqual(observed(good+good)[0],('held','unknown'))
        self.assertEqual(observed(b'prefix '+good)[0],('held','unknown'))
        self.assertEqual(observed(b'PB_B1_BOOT DEFERRED_CONTROL_HELD_STAGE_TIMEOUT\nPB_B1_BOOT DEFERRED_CONTROL_HELD\n')[0],('held','timeout'))
