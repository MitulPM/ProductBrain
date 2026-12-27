import json
import unittest
from unittest import mock
from scripts.b1_guest_suspend import protected_recipient_stock_preflight as probe
from scripts.b1_guest_suspend import protected_recipient_root as root
from scripts.b1_guest_suspend import protected_recipient_service as service

class StockPreflight(unittest.TestCase):
    def test_argv_same_stock_properties_distinct_diagnostic(self):
        expected=service.fixed_launch_argv()
        actual=probe.argv()
        self.assertEqual(actual[0:3],expected[0:3])
        self.assertEqual(actual[-4:],['--','/usr/bin/python3','-I',str(probe.CHILD)])
        for exact in ('--property=PrivateNetwork=yes','--property=RestrictAddressFamilies=AF_UNIX','--property=User=65533','--property=ProtectSystem=strict'):
            self.assertIn(exact,actual)
        self.assertIn('--unit='+probe.UNIT,actual)
        self.assertFalse(any(str(service.BASE) in x or str(service.BROKER) in x or service.UNIT in x for x in actual))
        with self.assertRaises(service.Held):service.qualified_launch_argv()

    def test_same_receipt_exact_fields_and_false_claim(self):
        startup={'candidate':'a'*40,'tree':'b'*40,'run':'1','attempt':'2','binary_sha256':'c'*64,
                 'state':'startup-observed','qualifies_recipient':False,'qualifies_product':False}
        raw=root.canonical(startup)
        row={k:startup[k] for k in ('candidate','tree','run','attempt','binary_sha256')}
        row.update(controller_pid=10,startup_sha256=root.digest(raw))
        self.assertEqual(probe.admission(root.canonical(row),raw),row)
        for key,value in [('candidate','d'*40),('run','2'),('startup_sha256','0'*64),('controller_pid',True),('extra',True)]:
            with self.subTest(key=key),self.assertRaises(service.Held):probe.admission(root.canonical({**row,key:value}),raw)
        with self.assertRaises(service.Held):probe.admission(root.canonical(row),root.canonical({**startup,'qualifies_recipient':True}))

    def test_wrong_uid_refuses_before_any_file_access(self):
        with mock.patch.object(probe.os,'getuid',return_value=0),mock.patch.object(probe.root,'read_exact',side_effect=AssertionError('must not read')):
            with self.assertRaises(service.Held):probe.child_probe()
