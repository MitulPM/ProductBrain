from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]/"scripts"), *sys.path]):
    from smoke_linux_codex_implementation_packet import PURPOSE, canonical, preview, select, setup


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
            requested=[]
            def callback(value):
                requested.append(value)
                return preview(owner,value)
            def packaged(receiver="receiver", reference=ref, at=101):
                return binding.read_preview(callback,receiver,PURPOSE,reference,clock=lambda:at)
            self.assertEqual(packaged(receiver="another"),{})
            self.assertEqual(packaged(reference="f"*32+"#text"),{})
            self.assertEqual(packaged(at=160),{})
            self.assertEqual(requested,[])
            self.assertEqual(packaged(),read())
            self.assertEqual(requested,[query])
            self.assertEqual(read(receiver="another"),{})
            self.assertEqual(read(purpose="send"),{})
            self.assertEqual(read(reference="f"*32+"#text"),{})
            self.assertEqual(read(at=160),{})
            self.assertEqual(read(replace(binding,digest="f"*64)),{})
            wrong={**query,"check_receipt":"e"*32}
            self.assertEqual(read(replace(binding,query=canonical(wrong))),{})
            self.assertNotEqual(approve(revise=True)["receipt"],query["baseline_receipt"])
            self.assertEqual(read(),{})

    def test_joined_opt_in_stays_in_ordinary_gui_and_keeps_existing_markers(self):
        verifier=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        before,ordinary=verifier.split("smoke_ordinary_gui() {",1)
        gui,after=ordinary.split("\n}\n",1)
        timeout='[[ "$packet_chain" != 1 ]] || gui_timeout=$((gui_timeout + 95))'
        self.assertNotIn("$packet_chain",before)
        self.assertNotIn(timeout,after)
        self.assertLess(gui.index('local packet_chain="${PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE:-0}"'),
                        gui.index('gui_timeout=$((gui_timeout + 108))'))
        self.assertLess(gui.index('gui_timeout=$((gui_timeout + 108))'),gui.index(timeout))
        self.assertLess(gui.index(timeout),gui.index('timeout --kill-after=5s'))
        self.assertIn('"${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}" == 1 && "${PB_ORDINARY_BUILD_CHAIN_SMOKE:-0}" == 1',gui)
        self.assertIn('if [[ "$9" == 1 ]]; then\n            grep -qx PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_CODEX_BUILD_PASS',gui)
        for marker in ("DIFF_HISTORY_PASS","DIFF_HISTORY_CODEX_PASS","BUILD_RECEIPTS_PASS","DIFF_HISTORY_CODEX_BUILD_PASS"):
            self.assertIn(f"grep -qx PRODUCTBRAIN_ORDINARY_{marker}",gui)
