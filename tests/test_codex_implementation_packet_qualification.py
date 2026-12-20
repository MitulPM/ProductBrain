from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]/"scripts"), *sys.path]):
    from smoke_linux_codex_implementation_packet import PURPOSE, canonical, select, setup


class LocalNativeDispatchSelectionTests(TestCase):
    def test_separate_selection_exact_then_expired_or_stale(self):
        with TemporaryDirectory() as folder:
            owner, query, approve = setup(Path(folder))
            ref = query["citation"]["reference"]
            binding = select(owner,query,"receiver",clock=lambda: 100)

            def read(selection=binding, receiver="receiver", purpose=PURPOSE, reference=ref, at=101):
                return selection.read(owner,receiver,purpose,reference,clock=lambda: at)

            packet=json.loads(read()["quote"])
            self.assertEqual(packet["checks"]["receipt"],query["check_receipt"])
            self.assertEqual(packet["decision"]["receipt"],query["baseline_receipt"])
            self.assertFalse(packet["transfer_allowed"])
            for key in ("PRIVATE-NAME.md","PRIVATE BYTES",folder):
                self.assertNotIn(key,canonical(packet))
            self.assertEqual(read(receiver="another"),{})
            self.assertEqual(read(purpose="send"),{})
            self.assertEqual(read(reference="f"*32+"#text"),{})
            self.assertEqual(read(at=160),{})
            self.assertEqual(read(replace(binding,digest="f"*64)),{})
            wrong={**query,"check_receipt":"e"*32}
            self.assertEqual(read(replace(binding,query=canonical(wrong))),{})
            self.assertNotEqual(approve(revise=True)["receipt"],query["baseline_receipt"])
            self.assertEqual(read(),{})
