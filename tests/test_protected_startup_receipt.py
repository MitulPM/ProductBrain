import json
import unittest
from scripts.b1_guest_suspend import seal_protected_startup_receipt as receipt,protected_recipient_service as service


class StartupReceiptTest(unittest.TestCase):
    def test_exact_startup_only_no_confinement_or_truthy_flags(self):
        value={"kind":"codex-startup-characterization","qualifies_recipient":False,"qualifies_product":False,
               "confined":False,"complete_trace":False,"state":"startup-observed",
               "call_categories":{"file":1,"process":1,"network":1,"memory":1,"runtime":1,
                                  "other":1,"unparsed":0,"resumed":0,"signals_or_exits":1},
               "first_path_classes":dict.fromkeys(("pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"),0)}
        self.assertEqual(receipt.projection(json.dumps(value).encode()),value)
        for bad in ({"state":"stream-timeout"},{"confined":True},{"qualifies_product":0},{"call_categories":{"other":0}},
                    {"first_path_classes":{"raw_path":1}},{"extra":"private"}):
            with self.assertRaises(service.Held):receipt.projection(json.dumps({**value,**bad}).encode())
