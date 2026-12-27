import unittest
from scripts.b1_guest_suspend import gui_orchestration as o, gui_first_launch_observer as obs, negative_connect_control as neg

class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.record={k:'a'*64 for k in o.ADMISSION_FIELDS-{'candidate','tree','driver_size','budget_seconds','guest_budget_seconds'}}
        self.record.update(candidate='b'*40,tree='c'*40,driver_size=123,budget_seconds=800,guest_budget_seconds=600)
        self.payload=o.canonical([[k,'a'*64] for k in sorted(o.GUEST_PAYLOAD_NAMES)]);self.record['source_manifest_sha256']=o.digest(self.payload)
    def test_canonical_binding_and_strict_budget(self):
        raw=o.admission_bytes(self.record);self.assertEqual(o.parse_admission(raw,o.digest(raw)),self.record)
        self.assertEqual(set(o.payload_binding(self.payload,self.record)),set(o.GUEST_PAYLOAD_NAMES))
        self.assertEqual(o.budget_seconds(0,2400,840,reviewed=True),840)
        for args in ((0,3000,840,True),(0,2400,840,False),(1,0,840,True),(0,2400,900,True)):
            with self.assertRaises(o.Held):o.budget_seconds(*args[:3],reviewed=args[3])
        for edited in (raw+b' ',raw.replace(b'"tree":',b'"extra":'),raw.replace(b'"driver_size":123',b'"driver_size":true')):
            with self.assertRaises(o.Held):o.parse_admission(edited,o.digest(edited))
        with self.assertRaises(o.Held):o.parse_admission(raw,'0'*64)
        with self.assertRaises(o.Held):o.payload_binding(self.payload+b' ',self.record)
        prepared={k:v for k,v in self.record.items() if k not in {'source_manifest_sha256','guest_budget_seconds'}}
        with self.assertRaises(o.Held):o.seal_host(prepared,self.payload,remaining=400)
        raw,sha=o.seal_host(prepared,self.payload,remaining=400,already_booted=True)
        self.assertEqual(o.parse_admission(raw,sha)['guest_budget_seconds'],400)
    def test_only_fixed_held_receipt(self):
        counts={name:1 for name in obs.NAMES}
        ordinary={'state':'ordinary_empty_storage_observed','candidate':self.record['candidate'],'tree':self.record['tree'],
                  'zero_imported_sample_records':True,'quit_writer_released':True,'ordinary_reopen_empty':True,
                  'provider_trace_observed':False,'owned_worker_trace_observed':False,'qualifies_product':False}
        witness={'state':'ordinary_storage_and_syscall_window_observed_routes_held','ordinary':ordinary,
                 'positive_socket_control':True,'trace_loss_zero':True,'event_counts':counts,'post_quit_observation_seconds':2,
                 'fd_object_causality_qualified':False,'delegated_queue_drain_qualified':False,'provider_trace_observed':False,'qualifies_product':False,
                 'direct_socket_taxonomy':obs.domain_held(),'negative_connect_control':neg.held()}
        result=o.validate_receipt(witness,self.record);self.assertEqual(result['state'],'ordinary_storage_observed_privacy_held');self.assertFalse(result['qualifies_product'])
        self.assertEqual(result['negative_connect_control'],neg.held())
        positive={"state":"denied_loopback_connect_observed","stage":"none",**{key:True for key in neg.PROOF_FIELDS},
                  "provider_trace_observed":False,"qualifies_product":False}
        result=o.validate_receipt({**witness,'negative_connect_control':positive},self.record)
        self.assertEqual(result['negative_connect_control'],positive)
        self.assertEqual(result['direct_socket_taxonomy'],obs.domain_held())
        self.assertFalse(result['provider_trace_observed'])
        self.assertFalse(result['qualifies_product'])
        from scripts.b1_guest_suspend import gui_only_host as h
        raw=h.MARKER+o.canonical({**result,'admission_sha256':'d'*64})+b'\n'+h.TERMINAL+b'\n'
        self.assertEqual(h.receipt(raw,self.record,'d'*64)['negative_connect_control'],positive)
        with self.assertRaises(o.Held):h.receipt(raw.replace(b'"connect_denied":true',b'"connect_denied":false'),self.record,'d'*64)
        with self.assertRaises(o.Held):o.validate_receipt({key:value for key,value in witness.items() if key!='negative_connect_control'},self.record)
        for wrong in ({'qualifies_product':True},{'provider_trace_observed':True},{'event_counts':{}},{'raw':'private'},
                      {'ordinary':{**ordinary,'candidate':'f'*40}},{'trace_loss_zero':False},
                      {'direct_socket_taxonomy':{**obs.domain_held(),'product_execs':2}},
                      {'negative_connect_control':{**neg.held(),'connect_denied':True}},
                      {'negative_connect_control':{**positive,'trace_loss_zero':False}},
                      {'negative_connect_control':{**positive,'provider_trace_observed':True}},
                      {'negative_connect_control':{**positive,'connect_denied':1}},
                      {'negative_connect_control':{**positive,'raw':'private'}}):
            with self.assertRaises(o.Held):o.validate_receipt({**witness,**wrong},self.record)
