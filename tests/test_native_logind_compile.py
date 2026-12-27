import hashlib
import os
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import native_logind_compile as c,native_logind_transport as t


class CompileReceiptTest(unittest.TestCase):
    def test_exact_receipt_rejects_unknown_fields_and_wrong_digest(self):
        row={"candidate":"a"*40,"tree":"b"*40,"source_sha256":"c"*64,"binary_sha256":"d"*64,
             "binary_size":123,"run":"42","attempt":"1","kind":c.KIND}
        raw=c.canonical(row)
        self.assertEqual(c.decode(raw,hashlib.sha256(raw).hexdigest()),row)
        for mutation in ({"binary_size":True},{"run":"0"},{"kind":"product_accepted"},{"extra":False}):
            with self.assertRaises(t.Held):c.canonical({**row,**mutation})
        with self.assertRaises(t.Held):c.decode(raw,"e"*64)

    def test_default_off_before_host_guard_and_exact_budget(self):
        with patch.dict(os.environ,{},clear=True),patch.object(c.host,"guard") as host:
            with self.assertRaises(t.Held):c.guard()
            host.assert_not_called()
        self.assertTrue(c.budget(10,10+64*60-945))
        self.assertFalse(c.budget(10,10+64*60-944))
        with self.assertRaises(t.Held):c.budget(10,9)

    def test_compiled_working_bytes_must_equal_exact_committed_sources(self):
        blobs={path:path.encode() for path in t.SOURCES}
        self.assertEqual(c.source_digest_exact(blobs.__getitem__,blobs.__getitem__),t.source_digest(blobs.__getitem__))
        for path in t.SOURCES:
            changed={**blobs,path:blobs[path]+b"changed"}
            with self.assertRaises(t.Held):c.source_digest_exact(blobs.__getitem__,changed.__getitem__)
